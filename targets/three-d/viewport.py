"""Draw the real Blender 3D editor on the private display, one frame per request."""
from itertools import groupby
import json
import math
from pathlib import Path
from queue import Empty, SimpleQueue
import struct
import sys
import time
from threading import Thread
import traceback

import bpy
import gpu
from mathutils import Quaternion
import numpy as np

# The plugin directory is a source or installed bundle, not a bytecode cache.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
from editor_windows import EditorWindows, TIMELINE, WindowPointer, screenshot, write_png
from workspaces import WorkspaceDeck
from agent_runtime import AgentRuntime


arguments = sys.argv[sys.argv.index('--') + 1:]
output = Path(arguments[0])
requests = SimpleQueue()


def reply(status):
    print('DSH_VIEWPORT ' + status, flush=True)


def read_requests():
    for line in sys.stdin:
        requests.put(json.loads(line))
    requests.put(None)


class Viewport:
    def __init__(self):
        self.window = bpy.context.window_manager.windows[0]
        self.workspaces = WorkspaceDeck(self.window)
        self.setup = self.activate_workspace('layout')
        self.area = None
        self.space = None
        self.pending = None
        self.pointer = WindowPointer(self.window)
        self.editors = EditorWindows(self.window)
        self.agent_runtime = AgentRuntime(self)
        self.project_path = str(bpy.data.filepath) if bpy.data.filepath else None
        self.drawn = False
        self.offscreen = None
        self.draw_handler = bpy.types.SpaceView3D.draw_handler_add(self.after_draw, (), 'WINDOW', 'POST_PIXEL')

    def find_main_view(self):
        # Workspace changes replace Areas/Spaces after Blender's event pump. Never
        # retain a previous workspace's region, including a VIEW_3D without RegionView3D.
        screen = getattr(self.window, 'screen', None)
        areas = [area for area in getattr(screen, 'areas', ()) if area.type == 'VIEW_3D']
        ready = [area for area in areas if getattr(area.spaces.active, 'region_3d', None) is not None]
        self.area = max(ready or areas, key=lambda area: area.width * area.height, default=None)
        self.space = self.area.spaces.active if self.area else None
        self.editors.settings.area = self.area

    def bind_workspace(self):
        self.find_main_view()
        if self.workspaces.current != 'layout' or self.space is None or getattr(self.space, 'region_3d', None) is None:
            return
        if hasattr(self, 'base_rotation'):
            return
        self.space.shading.type = 'SOLID'
        self.space.region_3d.view_perspective = 'PERSP'
        self.base_rotation = self.space.region_3d.view_rotation.copy()
        self.base_distance = self.space.region_3d.view_distance

    def activate_workspace(self, workspace):
        yield from self.workspaces.activate(workspace)
        self.bind_workspace()

    def editor_names(self, request):
        return [name for name in request.get('editors', ())
                if name != TIMELINE or self.workspaces.current == 'layout']

    def redraw(self):
        self.drawn = False
        for area in self.window.screen.areas:
            area.tag_redraw()
        if self.pending is not None:
            self.editors.redraw(self.editor_names(self.pending))

    def after_draw(self):
        if bpy.context.area == self.area:
            self.drawn = True

    def render(self, width, height):
        region = next(region for region in self.area.regions if region.type == 'WINDOW')
        view = self.space.region_3d
        projection = view.window_matrix.copy()
        # Preserve the scene's proportions and keep the longest axis framing consistent.
        source_scale = max(region.width, region.height)
        output_scale = max(width, height)
        projection[0][0] *= (output_scale / width) / (source_scale / region.width)
        projection[1][1] *= (output_scale / height) / (source_scale / region.height)
        with bpy.context.temp_override(window=self.window, area=self.area, region=region):
            if self.offscreen is not None and (self.offscreen.width, self.offscreen.height) != (width, height):
                self.offscreen.free()
                self.offscreen = None
            if self.offscreen is None:
                self.offscreen = gpu.types.GPUOffScreen(width, height)
            self.offscreen.draw_view3d(bpy.context.scene, bpy.context.view_layer, self.space,
                                       region, view.view_matrix, projection,
                                       do_color_management=True, draw_background=True)
            with self.offscreen.bind():
                frame = gpu.state.active_framebuffer_get()
                pixels = frame.read_color(0, 0, width, height, 4, 0, 'UBYTE')
                pixels.dimensions = width * height * 4
                rgba = np.asarray(pixels, dtype=np.uint8).reshape(height, width, 4)
                write_png(output, rgba[::-1, :, :3])

    def render_still(self, engine, size, samples=None):
        """Render the final scene through Blender's render pipeline, not GPUOffScreen."""
        if engine not in ('CYCLES', 'EEVEE'):
            raise ValueError('render.still engine must be CYCLES or EEVEE')
        if not isinstance(size, (list, tuple)) or len(size) != 2 or any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in size):
            raise ValueError('render.still size must be [width, height]')
        scene = bpy.context.scene
        render = scene.render
        output_path = Path(getattr(self, 'render_still_path', output.with_name('render-still.png'))).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = {
            'engine': render.engine,
            'resolution_x': render.resolution_x,
            'resolution_y': render.resolution_y,
            'resolution_percentage': render.resolution_percentage,
            'filepath': render.filepath,
            'file_format': render.image_settings.file_format,
        }
        sample_slots = []
        for owner, attribute in ((getattr(scene, 'cycles', None), 'samples'),
                                 (getattr(scene, 'eevee', None), 'taa_render_samples'),
                                 (getattr(scene, 'eevee', None), 'taa_samples')):
            if owner is not None and hasattr(owner, attribute):
                sample_slots.append((owner, attribute, getattr(owner, attribute)))
        actual_engine = engine
        try:
            if engine == 'CYCLES':
                render.engine = 'CYCLES'
            else:
                # Blender 5.x renamed EEVEE's RNA identifier; probe both without assuming bpy.
                for candidate in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE'):
                    try:
                        render.engine = candidate
                        actual_engine = candidate
                        break
                    except TypeError:
                        continue
                else:
                    raise ValueError('EEVEE render engine identifier is unavailable')
            render.resolution_x, render.resolution_y = size
            render.resolution_percentage = 100
            render.filepath = str(output_path)
            render.image_settings.file_format = 'PNG'
            if output_path.exists():
                output_path.unlink()
            if samples is not None:
                owner = scene.cycles if actual_engine == 'CYCLES' else getattr(scene, 'eevee', None)
                attributes = ('samples',) if actual_engine == 'CYCLES' else ('taa_render_samples', 'taa_samples')
                attribute = next((name for name in attributes if owner is not None and hasattr(owner, name)), None)
                if attribute is None:
                    raise ValueError('requested render samples are unsupported by this engine')
                setattr(owner, attribute, samples)
            result = bpy.ops.render.render(write_still=True)
            if 'FINISHED' not in result or not output_path.is_file():
                raise RuntimeError('Blender did not produce the requested still render')
            return {'filepath': str(output_path), 'width': size[0], 'height': size[1],
                    'engine': engine, 'engineIdentifier': actual_engine,
                    **({'samples': samples} if samples is not None else {})}
        finally:
            render.engine = snapshot['engine']
            render.resolution_x = snapshot['resolution_x']
            render.resolution_y = snapshot['resolution_y']
            render.resolution_percentage = snapshot['resolution_percentage']
            render.filepath = snapshot['filepath']
            render.image_settings.file_format = snapshot['file_format']
            for owner, attribute, value in sample_slots:
                setattr(owner, attribute, value)

    def capture_window(self, width, height):
        # Blender composites the popup and the 3D editor into the same native window.
        native = output.with_name('native.png')
        screenshot(self.window, native)
        with native.open('rb') as stream:
            source_width, source_height = struct.unpack('>II', stream.read(24)[16:24])
        if (source_width, source_height) == (width, height):
            native.replace(output)
            return (0, 0, width, height)
        scale = min(width / source_width, height / source_height)
        fitted_width = max(1, round(source_width * scale))
        fitted_height = max(1, round(source_height * scale))
        left = (width - fitted_width) // 2
        top = (height - fitted_height) // 2
        image = bpy.data.images.load(str(native), check_existing=False)
        try:
            image.scale(fitted_width, fitted_height)
            pixels = np.empty(fitted_width * fitted_height * 4, dtype=np.float32)
            image.pixels.foreach_get(pixels)
            rgb = np.rint(pixels.reshape(fitted_height, fitted_width, 4)[::-1, :, :3] * 255).astype(np.uint8)
            canvas = np.zeros((height, width, 3), dtype=np.uint8)
            canvas[top:top + fitted_height, left:left + fitted_width] = rgb
            write_png(output, canvas)
        finally:
            bpy.data.images.remove(image)
        return (left, top, fitted_width, fitted_height)

    def apply_request(self, request):
        # Human panel frame/input path, separate from AgentRuntime.execute's command
        # pause gate. Pausing the Agent must still allow human orbit/pan/zoom and
        # read-only frames. Do not route this path through Agent view.set or resume
        # the Agent temporarily to service it.
        interactive = 'input' in request
        if interactive and request['input']:
            self.agent_runtime.last_input_ts = time.monotonic()
        workspace = request.get('workspace') if interactive else 'layout'
        if workspace and workspace != self.workspaces.current:
            self.pointer.dispatch([{'kind': 'escape'}])
            for name in self.editors.visible:
                self.editors.dismiss(name)
            yield
            yield from self.activate_workspace(workspace)

        if not interactive:
            yaw, pitch, scale = request['camera']
            view = self.space.region_3d
            view.view_rotation = (Quaternion((0, 0, 1), math.radians(yaw)) @ self.base_rotation
                                  @ Quaternion((1, 0, 0), math.radians(pitch)))
            view.view_distance = self.base_distance * scale
            return

        names = self.editor_names(request)
        yield from self.editors.prepare(names)
        if self.editors.sync(names):
            yield

        shading = request.get('shading')
        if shading is not None:
            if self.space is None:
                raise RuntimeError('This workspace has no 3D editor')
            self.space.shading.type = shading

        events = [event for event in request['input']
                  if event.get('editor') != TIMELINE or TIMELINE in names]
        if request.get('generation') is None:
            if self.pointer.buttons:
                events = [{'kind': 'cancel'}]
            for name in names:
                if self.editors.pointers[name].buttons:
                    events = [*events, {'kind': 'cancel', 'editor': name}]
        # Blender drains each window's queue separately. Yield between target changes
        # so events still take effect in the request's order across windows.
        for name, batch in groupby(events, key=lambda event: event.get('editor')):
            if name is None:
                self.pointer.dispatch(batch)
            else:
                self.editors.dispatch(name, batch)
            yield
        if events:
            self.find_main_view()
            if self.editors.sync(names):
                yield

    def advance_setup(self):
        try:
            next(self.setup)
        except StopIteration:
            self.setup = None
            self.redraw()

    def tick(self):
        try:
            if getattr(self, 'command', None) is not None:
                request, iterator = self.command
                fields = ('id', 'targetId', 'generation', 'runtimeGeneration')
                response = {key: request.get(key) for key in fields}
                try:
                    next(iterator)
                    return 0.02
                except StopIteration as completed:
                    response.update({'channel': 'command-reply', 'ok': True, 'result': completed.value})
                except Exception as error:
                    response.update({'channel': 'command-reply', 'ok': False,
                                     'error': {'code': getattr(error, 'code', 'BLENDER_COMMAND_FAILED'),
                                               'message': str(error)[:512], **getattr(error, 'details', {})}})
                self.command = None
                reply('command ' + json.dumps(response, separators=(',', ':'), ensure_ascii=True))
                return 0.02
            if self.setup is not None:
                self.advance_setup()
                return 0.02
            if self.pending is not None and (self.area is None or self.drawn):
                request = self.pending
                self.pending = None
                if 'input' in request:
                    content = self.capture_window(*request['size'])
                    names = self.editor_names(request)
                    self.editors.capture(names, output)
                    shading = self.space.shading.type if self.space else 'NONE'
                    frame = 'frame ' + ' '.join(map(str, (*content, shading, self.workspaces.current)))
                    playing = self.window.screen.is_animation_playing or self.editors.is_playing(TIMELINE)
                    reply(frame + (' playing' if playing else ''))
                else:
                    self.render(*request['size'])
                    reply('frame')
            if self.pending is None:
                request = requests.get_nowait()
                if request is None:
                    bpy.ops.wm.quit_blender()
                    return None
                if isinstance(request, dict) and request.get('channel') == 'command':
                    fields = ('id', 'targetId', 'generation', 'runtimeGeneration')
                    response = {key: request.get(key) for key in fields}
                    try:
                        if any(not isinstance(response[key], (str, int)) or isinstance(response[key], bool) for key in fields):
                            raise ValueError('invalid command identity')
                        result = self.agent_runtime.execute(request)
                        if hasattr(result, '__next__'):
                            self.command = (request, result)
                            return 0.02
                        response.update({'channel': 'command-reply', 'ok': True, 'result': result})
                    except Exception as error:
                        response.update({'channel': 'command-reply', 'ok': False,
                                         'error': {'code': getattr(error, 'code', 'BLENDER_COMMAND_FAILED'), 'message': str(error)[:512], **getattr(error, 'details', {})}})
                    reply('command ' + json.dumps(response, separators=(',', ':'), ensure_ascii=True))
                    return 0.02
                if isinstance(request, list):
                    request = {'camera': request, 'size': (960, 540)}
                self.pending = request
                self.setup = self.apply_request(request)
                self.advance_setup()
        except Empty:
            pass
        except Exception:
            traceback.print_exc()
            self.pending = None
            self.setup = None
            reply('error')
        return 0.02


def start():
    try:
        if len(arguments) > 1:
            # Keep the factory screens. A saved maximized or full-screen editor can
            # otherwise toggle back to the project's original layout during setup.
            project = Path(arguments[1])
            try:
                result = bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
            except RuntimeError:
                reply('project-error')
                return
            if 'FINISHED' not in result or Path(bpy.data.filepath).resolve() != project.resolve():
                reply('project-error')
                return
        # Load the isolated preferences before setting up the debug window.
        preferences_file = Path(bpy.utils.user_resource('CONFIG', path='userpref.blend'))
        if preferences_file.is_file():
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
                bpy.ops.wm.read_userpref()
        preferences = bpy.context.preferences
        preferences.use_preferences_save = False
        preferences.view.show_splash = False
        preferences.view.use_save_prompt = False
        preferences.filepaths.temporary_directory = str(output.parent)
        preferences.filepaths.use_auto_save_temporary_files = False
        viewport = Viewport()
        Thread(target=read_requests, daemon=True).start()
        # Project open/reload replaces data; the command queue must survive file loads.
        bpy.app.timers.register(viewport.tick, persistent=True)
        print(f'DSH_VIEWPORT {bpy.app.version_string}', flush=True)
    except Exception:
        traceback.print_exc()
        reply('error')


bpy.context.preferences.view.show_splash = False
bpy.app.timers.register(start, first_interval=0.1)
