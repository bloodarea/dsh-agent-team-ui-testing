"""Procedural classroom cutaway candidate built with the plugin kit."""
import math
import random
import bpy

import dsh_blender_kit as kit
from build_character import rgba, mat, assign


def box(name, size, location, material, bevel=0.0):
    obj = kit.geo.make_box(size, name=name, location=location)
    if bevel:
        mod = obj.modifiers.new('SoftEdges', 'BEVEL')
        mod.width, mod.segments = bevel, 2
    assign(obj, material)
    return obj


def build_classroom():
    """Return ceiling height and a technical build record."""
    rnd = random.Random(9053)
    concrete = mat('Build.WallPlaster', '#d2cfc7', .86)
    floor_mat = mat('Build.FloorConcrete', '#9a9a94', .82)
    slab_dark = mat('Build.SectionEdge', '#6d767a', .8)
    wood = kit.material.pbr_wood(name='Build.DeskWood', base_color=rgba('#b27c45'), roughness=.52)
    wood_dark = kit.material.pbr_wood(name='Build.TrimWood', base_color=rgba('#68442c'), roughness=.5)
    green = mat('Board.ChalkGreen', '#1e4c42', .79)
    white = mat('Board.ChalkWhite', '#e7e4d8', .85)
    screen = mat('Board.ProjectionWhite', '#dedbd1', .68)
    black = mat('Metal.BlackStand', '#22252a', .34, .45, kind='metal')
    steel = kit.material.pbr_metal(name='Metal.GrilleSteel', base_color=rgba('#6c777e'), roughness=.34)
    glass = kit.material.pbr_glass(name='Build.WindowGlass', base_color=rgba('#a8ccd5'), roughness=.1)
    blue = mat('Furniture.SeatBlue', '#397da9', .48)
    teal = mat('Furniture.SeatTeal', '#3d9892', .48)
    orange = mat('Furniture.SeatOrange', '#c86d32', .5)
    flag = mat('Decor.FlagRed', '#b52b22', .62)
    yellow = mat('Decor.FlagYellow', '#e7bf3c', .6)
    paper = mat('Decor.NoticePaper', '#e6e0cd', .9)
    floor_z = .15
    room_w, room_d, wall_h = 8.8, 6.4, 3.15
    center_y = .0
    # Floating cutaway slab, three walls; front wall is deliberately absent.
    box('Room.Slab', (room_w, room_d, .22), (0, 0, 0), slab_dark)
    box('Room.Floor', (room_w - .12, room_d - .12, .05), (0, 0, floor_z), floor_mat)
    box('Room.BackWall', (room_w, .15, wall_h), (0, room_d / 2 - .075, floor_z + wall_h / 2), concrete)
    box('Room.LeftWall', (.15, room_d, wall_h), (-room_w / 2 + .075, 0, floor_z + wall_h / 2), concrete)
    box('Room.RightWallBase', (.15, room_d, .85), (room_w / 2 - .075, 0, floor_z + .425), concrete)
    box('Room.RightWallTop', (.15, room_d, .55), (room_w / 2 - .075, 0, floor_z + wall_h - .275), concrete)
    # Right wall pillars between three tall barred windows.
    for y in (-2.75, -.9, .9, 2.75):
        box('Room.RightWallPier.%+.2f' % y, (.15, .55, 1.8),
            (room_w / 2 - .075, y, floor_z + 1.65), concrete)
    for wi, wy in enumerate((-1.82, 0, 1.82)):
        for k, yy in enumerate((wy - .55, wy + .55)):
            box('Window.FrameV.%d.%d' % (wi, k), (.11, .06, 1.85),
                (room_w / 2 - .13, yy, floor_z + 1.62), white)
        for k, zz in enumerate((.72, 1.62, 2.52)):
            box('Window.FrameH.%d.%d' % (wi, k), (.11, 1.16, .055),
                (room_w / 2 - .13, wy, zz), white)
        box('Window.Glass.%d' % wi, (.025, 1.04, 1.75),
            (room_w / 2 - .165, wy, floor_z + 1.62), glass)
        for k in range(5):
            box('Window.Grille.%d.%d' % (wi, k), (.045, .035, 1.82),
                (room_w / 2 - .19, wy - .42 + k * .21, floor_z + 1.62), steel)
    # Raised teaching platform and three steps.
    box('Platform.Main', (4.8, 1.25, .24), (0, 2.4, floor_z + .12), concrete)
    box('Platform.Step1', (4.8, .35, .16), (0, 1.62, floor_z + .08), concrete)
    box('Platform.Step2', (4.8, .32, .08), (0, 1.30, floor_z + .04), concrete)
    # Chalkboard assembly and projection screen.
    box('Board.MainFrame', (4.55, .12, 1.42), (-.45, room_d / 2 - .16, 2.02), wood_dark)
    box('Board.MainGreen', (4.35, .035, 1.22), (-.45, room_d / 2 - .225, 2.02), green)
    for k in range(9):
        # Short chalk strokes evoke the written board without inventing text.
        w = .24 + (.14 if k % 3 == 0 else 0)
        box('Board.ChalkLine.%02d' % k, (w, .012, .035),
            (-1.65 + (k % 3) * 1.0 + .12, room_d / 2 - .247, 2.36 - (k // 3) * .21), white)
    box('Board.SecondaryFrame', (1.12, .10, 1.14), (2.18, room_d / 2 - .17, 1.96), wood_dark)
    box('Board.SecondaryGreen', (1.01, .03, 1.02), (2.18, room_d / 2 - .228, 1.96), green)
    box('Board.ProjectionScreen', (1.28, .055, 1.03), (3.32, room_d / 2 - .19, 2.16), screen)
    box('Board.ScreenCase', (1.38, .11, .085), (3.32, room_d / 2 - .20, 2.70), white)
    # Flag above the blackboard and standing flag by the lectern.
    box('Flag.WallFabric', (.72, .025, .46), (0, room_d / 2 - .18, 2.92), flag)
    box('Flag.WallStar', (.08, .012, .08), (0, room_d / 2 - .20, 2.93), yellow)
    beam_stand = kit.geo.make_cylinder(.016, 1.58, 12, name='Flag.Pole', location=(-3.5, 2.45, 1.20))
    assign(beam_stand, steel)
    box('Flag.StandFabric', (.42, .02, .28), (-3.29, 2.45, 1.76), flag)
    box('Flag.StandBase', (.24, .24, .05), (-3.5, 2.45, .47), black)
    # Multimedia lectern: body, top, screen, keyboard and cable.
    box('Lectern.Body', (1.05, .62, .88), (0, 2.28, floor_z + .24 + .44), wood_dark)
    box('Lectern.Top', (1.2, .72, .07), (0, 2.28, floor_z + .24 + .91), wood)
    box('Lectern.Screen', (.44, .035, .29), (-.25, 2.02, floor_z + .24 + 1.17), black)
    box('Lectern.ScreenFace', (.39, .016, .24), (-.25, 2.0, floor_z + .24 + 1.17), screen)
    box('Lectern.Keyboard', (.39, .18, .025), (.25, 2.13, floor_z + .24 + .98), black)
    kit.geo.make_cylinder(.025, .42, 12, name='Ceiling.ProjectorDrop',
                          location=(0, 1.5, 2.74)).data.materials.append(black)
    box('Ceiling.Projector', (.55, .38, .16), (0, 1.5, 2.43), white)
    kit.geo.make_cylinder(.055, .10, 20, name='Ceiling.ProjectorLens',
                          location=(0, 1.27, 2.41)).rotation_euler.x = math.radians(90)
    bpy.data.objects['Ceiling.ProjectorLens'].data.materials.append(black)
    for k in range(3):
        box('Ceiling.Fluorescent.%d' % k, (1.35, .25, .055), (-2.4 + k * 2.4, 1.25, 2.92), white)
    # Tiered rows: 4 tiers rising toward the chalkboard, 6 desks each.
    row_y = [1.08, .28, -.52, -1.32]
    tier_top = [floor_z + .48, floor_z + .36, floor_z + .24, floor_z + .12]
    desk_shared = None
    chair_meshes = []
    desks = chairs = 0
    for ri, (y, ztop) in enumerate(zip(row_y, tier_top)):
        if ri < 3:
            box('Tier.%d' % ri, (7.95, .78, .12), (0, y + .04, ztop - .06), concrete)
        for ci in range(6):
            x = -3.35 + ci * 1.34
            dz = ztop
            # Desk: wooden top + shared steel legs. Chair faces the board (+Y).
            top = box('Desk.%d.%d.Top' % (ri, ci), (1.04, .52, .055), (x, y + .17, dz + .76), wood, .012)
            for sx in (-.44, .44):
                for sy in (-.18, .18):
                    box('Desk.%d.%d.Leg.%s%s' % (ri, ci, 'L' if sx < 0 else 'R', 'F' if sy < 0 else 'B'),
                        (.045, .045, .73), (x + sx, y + .17 + sy, dz + .365), steel)
            box('Desk.%d.%d.Bookwell' % (ri, ci), (.86, .18, .035),
                (x, y + .20, dz + .72), wood_dark)
            # Chair colours rotate across reference's blue/teal/orange palette.
            colour = (blue, teal, orange)[(ri + ci) % 3]
            sx = x + .05 if ci % 2 else x - .05
            box('Chair.%d.%d.Seat' % (ri, ci), (.43, .39, .062), (sx, y - .24, dz + .44), colour, .02)
            box('Chair.%d.%d.Back' % (ri, ci), (.43, .045, .38), (sx, y - .445, dz + .68), colour, .018)
            for sx2 in (-.17, .17):
                for sy2 in (-.10, .10):
                    box('Chair.%d.%d.Leg.%s%s' % (ri, ci, 'L' if sx2 < 0 else 'R', 'F' if sy2 < 0 else 'B'),
                        (.032, .032, .42), (sx + sx2, y - .24 + sy2, dz + .21), steel)
            box('Chair.%d.%d.ArmRest' % (ri, ci), (.46, .30, .04),
                (sx, y - .22, dz + .63), steel)
            desks += 1
            chairs += 1
    # Wall clock, notice board and a waste bin for scale/story clusters.
    clock = kit.geo.make_cylinder(.20, .045, 40, name='Decor.Clock',
                                  location=(-3.16, room_d / 2 - .17, 2.82))
    clock.rotation_euler.x = math.radians(90)
    assign(clock, white)
    box('Decor.ClockHand', (.018, .015, .13), (-3.16, room_d / 2 - .205, 2.84), black)
    box('Decor.Notice', (1.15, .035, .56), (-2.6, 1.55, 2.54), paper)
    box('Decor.NoticeFrame', (1.23, .045, .64), (-2.6, 1.57, 2.54), wood_dark)
    kit.geo.make_cylinder(.17, .36, 24, name='Decor.Bin', location=(-3.92, 1.65, floor_z + .18)).data.materials.append(black)
    kit.qa.recalc_normals_outside(clock)
    return 3.15, {'desks': desks, 'chairs': chairs, 'rows': len(row_y), 'columns': 6,
                  'tiers': len(tier_top), 'platformHeightM': .24, 'roomW': room_w,
                  'roomD': room_d, 'wallH': wall_h}

