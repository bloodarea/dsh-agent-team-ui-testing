"""Low-detail technical scene candidates for the five remaining campus panels."""
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'targets/three-d'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy
import dsh_blender_kit as kit
from build_character import mat, assign, render_set


def box(name, size, loc, material, bevel=0.0):
    o = kit.geo.make_box(size, name=name, location=loc)
    if bevel:
        m = o.modifiers.new('Soft', 'BEVEL')
        m.width, m.segments = bevel, 2
    assign(o, material)
    return o


def cyl(name, r, d, loc, material, axis='Z', seg=20):
    o = kit.geo.make_cylinder(r, d, seg, name=name, location=loc)
    if axis == 'X':
        o.rotation_euler.y = math.pi / 2
    elif axis == 'Y':
        o.rotation_euler.x = math.pi / 2
    assign(o, material)
    return o


def build_other(kind):
    concrete = mat('Scene.Concrete', '#cbc8be', .85)
    white = mat('Scene.White', '#e3e2dc', .68)
    wood = kit.material.pbr_wood(name='Scene.Wood', base_color=(.45, .28, .13), roughness=.52)
    darkwood = kit.material.pbr_wood(name='Scene.DarkWood', base_color=(.20, .11, .055), roughness=.55)
    steel = kit.material.pbr_metal(name='Scene.Steel', base_color=(.55, .59, .62), roughness=.35)
    dark = mat('Scene.DarkMetal', '#30343a', .35, .45, kind='metal')
    blue = mat('Scene.Blue', '#397da9', .48)
    orange = mat('Scene.Orange', '#c86d32', .5)
    teal = mat('Scene.Teal', '#3d9892', .48)
    yellow = mat('Scene.Yellow', '#dfbb3f', .55)
    red = mat('Scene.Red', '#b6312b', .55)
    green = mat('Scene.Green', '#2e5d4a', .72)
    soil = mat('Scene.Soil', '#6f563d', .95)
    box('Scene.Slab', (8.8, 6.4, .18), (0, 0, .03), concrete)
    box('Scene.Floor', (8.6, 6.2, .04), (0, 0, .14),
        soil if kind == 'sports-field' else mat('Scene.Floor', '#9b9c95', .86))
    if kind == 'dorm-interior':
        box('Scene.BackWall', (8.8, .15, 3.0), (0, 3.12, 1.65), concrete)
        box('Scene.LeftWall', (.15, 6.3, 3.0), (-4.32, 0, 1.65), concrete)
        for k in range(4):
            x = -3.0 + k * 2.0
            box('PanelItem.上床下桌.%d.Frame' % k, (1.65, .85, 1.15), (x, 2.1, .78), darkwood)
            box('PanelItem.上床下桌.%d.Desk' % k, (1.55, .62, .07), (x, 2.05, 1.22), wood)
            box('PanelItem.上床下桌.%d.Mattress' % k, (1.6, .82, .16), (x, 2.1, 2.02), white)
            for xx in (-.78, .78):
                for yy in (-.37, .37):
                    box('PanelItem.上床下桌.%d.Post' % k, (.06, .06, 1.85), (x + xx, 2.1 + yy, 1.05), steel)
        box('PanelItem.储物柜与行李箱.Locker', (1.0, .5, 1.9), (-3.55, 1.4, 1.09), teal)
        box('PanelItem.储物柜与行李箱.Suitcase', (.58, .34, .76), (-3.55, .92, .52), red)
        box('PanelItem.空调内机', (1.05, .25, .30), (-2.8, 2.9, 2.72), white)
        box('PanelItem.空调外机', (.85, .42, .61), (3.65, .4, .48), white)
        cyl('Fan.Outdoor', .23, .04, (3.65, .17, .53), dark, 'Y')
        cyl('PanelItem.保温瓶', .085, .34, (-2.25, 1.98, 1.45), red)
    elif kind == 'dorm-building':
        box('Scene.Floor', (8.6, 3.0, .1), (0, 0, .19), mat('Scene.CorridorFloor', '#a5b5b1', .7))
        box('Scene.BackWall', (8.8, .15, 2.8), (0, 1.65, 1.5), concrete)
        for k in range(4):
            box('PanelItem.公共洗漱槽.%d' % k, (1.45, .55, .22), (-2.8 + k * 1.85, .95, .86), white)
            cyl('WashTap.%d' % k, .025, .27, (-2.8 + k * 1.85, .95, 1.08), steel)
        for k in range(3):
            box('PanelItem.多层鞋架.%d.Frame' % k, (1.05, .36, 1.4), (3.5, .9 - k * .02, .72 + k * .01), darkwood)
            for j in range(4):
                box('ShoeShelf.%d.%d' % (k, j), (.95, .3, .035), (3.5, .88, .25 + j * .3), wood)
        box('PanelItem.饮水机', (.48, .48, 1.15), (2.3, 1.05, .59), white)
        cyl('WaterBottle', .18, .40, (2.3, 1.05, 1.37), blue)
        box('PanelItem.消防栓箱', (.62, .20, .72), (-3.65, 1.53, 1.32), red)
        for k in range(2):
            cyl('PanelItem.走廊管线.%d' % k, .055, 8.0, (0, 1.45, 2.45 - k * .41), steel, 'X')
    elif kind == 'canteen':
        box('Scene.BackWall', (8.8, .15, 3.0), (0, 3.12, 1.65), concrete)
        for r in range(3):
            for c in range(4):
                x, y = -3.0 + c * 2.0, -1.1 + r * 1.25
                box('PanelItem.蓝橘连体餐桌椅.%d.%d.Table' % (r, c), (1.1, .65, .065), (x, y, .84),
                    blue if (r + c) % 2 == 0 else orange)
                for sx in (-.55, .55):
                    box('CanteenBench.%d.%d' % (r, c), (.26, .65, .06), (x + sx, y, .52), orange if sx < 0 else blue)
                    box('CanteenLeg.%d.%d' % (r, c), (.05, .05, .45), (x + sx, y, .31), steel)
        box('PanelItem.不锈钢打餐台', (4.4, .65, .94), (0, 2.35, .61), steel)
        for k in range(5):
            box('ServingTray.%d' % k, (.58, .4, .03), (-1.65 + k * .83, 2.28, 1.10), white)
        box('PanelItem.餐盘回收架', (1.2, .45, 1.1), (-3.45, 1.0, .69), steel)
        for j in range(4):
            box('TrayRackShelf.%d' % j, (1.15, .42, .04), (-3.45, 1.0, .35 + j * .23), white)
        box('PanelItem.调料台与餐具箱', (1.25, .55, .72), (3.25, .35, .51), darkwood)
        box('PanelItem.商用冷藏柜', (.95, .72, 1.9), (3.5, 2.38, 1.09), white)
        box('FridgeDoor', (.82, .025, 1.68), (3.5, 2.0, 1.10), steel)
    elif kind == 'sports-field':
        for side, x in enumerate((-3.4, 3.4)):
            box('PanelItem.户外篮球架.%d.Base' % side, (.75, .75, .15), (x, 2.0, .23), dark)
            box('PanelItem.户外篮球架.%d.Pole' % side, (.12, .12, 3.25), (x, 2.0, 1.8), steel)
            box('PanelItem.户外篮球架.%d.Board' % side, (1.7, .08, 1.05), (x, 1.68, 3.12), white)
            cyl('PanelItem.户外篮球架.%d.Hoop' % side, .24, .04, (x, 1.48, 2.90), orange, 'Y')
        box('PanelItem.移动球车.Base', (1.25, .7, .10), (-.4, -.3, .30), steel)
        for k in range(4):
            kx, ky = (-.72 + k % 2 * .62, -.44 + k // 2 * .42)
            kit.geo.make_sphere if False else None
            ell = kit.geo.make_sphere(.18, 16, 10, name='Ball.%d' % k, location=(kx, ky, .52))
            ell.data.materials.append(orange)
        for k in range(3):
            cyl('PanelItem.单双杠.%d' % k, .035, 2.0, (1.2 + k * .6, .8, .96), steel, 'X')
        for k in range(4):
            box('PanelItem.水泥看台.%d' % k, (5.8, .52, .22), (0, -2.2 + k * .48, .30 + k * .22), concrete)
        box('PanelItem.直饮水台与垃圾桶.Fountain', (.65, .5, .9), (2.8, -.45, .60), white)
        cyl('PanelItem.直饮水台与垃圾桶.Bin', .20, .48, (3.55, -.45, .39), dark)
    elif kind == 'teaching-building':
        box('PanelItem.教学楼主体', (4.8, 2.3, 3.0), (-.8, 1.5, 1.65), concrete)
        for floor in range(2):
            for k in range(4):
                box('Window.%d.%d' % (floor, k), (.65, .06, .82), (-2.4 + k * 1.1, .33, .88 + floor * 1.35), blue)
        box('PanelItem.楼层外挂楼梯', (1.05, 2.0, .12), (2.6, 1.5, 1.45), steel)
        for k in range(6):
            box('StairStep.%d' % k, (.65, .44, .12), (2.55, .55 + k * .32, .30 + k * .24), steel)
        box('PanelItem.车棚与单车.Canopy', (2.8, 1.25, .09), (-2.6, -1.65, 1.76), teal)
        for x in (-3.85, -2.6, -1.35):
            box('CanopyPost', (.06, .06, 1.65), (x, -1.65, .97), steel)
        for k in range(2):
            cyl('Bike.%d.WheelA' % k, .22, .045, (-3.2 + k * .65, -1.72, .56), dark, 'X')
            cyl('Bike.%d.WheelB' % k, .22, .045, (-2.72 + k * .65, -1.72, .56), dark, 'X')
            box('Bike.%d.Frame' % k, (.60, .035, .035), (-2.96 + k * .65, -1.72, .68), orange)
        box('PanelItem.校训石刻', (1.5, .55, .78), (2.75, -1.65, .56), mat('Scene.Stone', '#98958b', .9))
        box('PanelItem.校园宣传栏', (1.65, .12, 1.18), (-.7, -1.2, 1.15), darkwood)
        box('BulletinPaper', (1.42, .04, .92), (-.7, -1.12, 1.15), white)
        cyl('PanelItem.楼顶水箱', .40, .95, (1.2, 1.8, 3.62), white)
        for k in range(2):
            box('PanelItem.楼顶空调组.%d' % k, (.75, .56, .52), (-1.8 + k * 1.0, 1.6, 3.41), white)
    return 3.15, {'kind': kind}

