"""Give the identified K-03 new faces an independent, UV-free skin material.

Each boundary vertex used by patch faces gets an averaged original BaseColor
color sampled from adjacent old faces' UVs (original atlases). New faces use a
new material slot reading that vertex-color attribute with no normal map.
This is an experimental alternative to atlas UV stripes; not final acceptance.
"""
import argparse,json,sys
from pathlib import Path
import bpy,numpy as np
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from r8_04_k03_section_probe import sha

def img_for_base(mat):
    if not mat or not mat.use_nodes: return None
    for n in mat.node_tree.nodes:
        if n.type=='BSDF_PRINCIPLED':
            inp=n.inputs.get('Base Color')
            if inp and inp.is_linked:
                src=inp.links[0].from_node
                img=getattr(src,'image',None)
                if img: return img
    for n in mat.node_tree.nodes:
        if n.type=='TEX_IMAGE' and n.image and n.image.name.startswith('Color_'):
            return n.image
    return None

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--blend',required=True); ap.add_argument('--patch-ids',required=True); ap.add_argument('--report',required=True); ap.add_argument('--save-blend',required=True)
    a=ap.parse_args(sys.argv[sys.argv.index('--')+1:]); src=Path(a.blend)
    bpy.ops.wm.open_mainfile(filepath=str(src),load_ui=False,use_scripts=False)
    obj=bpy.data.objects['SKIN']; me=obj.data
    patch=np.load(a.patch_ids).astype(np.int64); pset=set(patch.tolist())
    tris=np.empty(len(me.polygons)*3,np.int32); me.polygons.foreach_get('vertices',tris); tris=tris.reshape(-1,3)
    pverts=np.unique(tris[patch]); pvset=set(pverts.tolist())
    print('PATCH',len(patch),len(pverts),flush=True)
    # small resized copies for sampling base color from original atlases
    imgs={}; smalls={}; arrs={}
    for si,slot in enumerate(obj.material_slots):
        m=slot.material; img=img_for_base(m)
        if img is None: continue
        key=img.name
        if key not in imgs:
            sm=img.copy(); sm.scale(512,512); buf=np.empty(512*512*4,np.float32); sm.pixels.foreach_get(buf)
            arrs[key]=buf.reshape(-1,4); smalls[key]=sm; imgs[key]=img; print('SAMPLE_IMG',key,tuple(img.size),flush=True)
    # gather old loop samples at patch boundary vertices
    loops=np.empty(len(me.loops),np.int32); me.loops.foreach_get('vertex_index',loops)
    uv=np.empty(len(me.loops)*2,np.float32); me.uv_layers[0].data.foreach_get('uv',uv); uv=uv.reshape(-1,2)
    mat_by_face=np.empty(len(me.polygons),np.int32); me.polygons.foreach_get('material_index',mat_by_face)
    # map source face->its material's image key
    imgkey_by_mat={}
    for si,slot in enumerate(obj.material_slots):
        im=img_for_base(slot.material)
        if im is not None: imgkey_by_mat[si]=im.name
    colors={int(v):[] for v in pverts.tolist()}
    n_old_samples=0
    for fi in range(len(me.polygons)):
        if fi in pset: continue
        mkey=imgkey_by_mat.get(int(mat_by_face[fi]))
        if mkey is None: continue
        base=tris[fi]
        if not any(int(v) in pvset for v in base): continue
        ls=fi*3
        for k in range(3):
            vi=int(loops[ls+k])
            if vi not in pvset: continue
            u=float(uv[ls+k,0])%1.0; v=float(uv[ls+k,1])%1.0
            x=min(511,max(0,int(round(u*511)))); y=min(511,max(0,int(round(v*511))))
            c=arrs[mkey][y*512+x,:3].astype(np.float64)
            colors[vi].append(c); n_old_samples+=1
    # final per-vertex colors averaged from adjacent old UV samples
    newcol=np.zeros((len(me.vertices),4),np.float32); newcol[:,3]=1.0
    got=0
    for vi,ch in colors.items():
        if ch:
            c=np.mean(ch,axis=0)
            # Image.pixels for the packed sRGB Color maps was observed as
            # display-encoded (an unconverted patch rendered almost white).
            newcol[vi,:3]=np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4); got+=1
    print('SAMPLED',n_old_samples,got,flush=True)
    # color attribute name
    cname='K03_PatchColor'
    old=me.color_attributes.get(cname)
    if old: me.color_attributes.remove(old)
    att=me.color_attributes.new(cname,'FLOAT_COLOR','POINT')
    att.data.foreach_set('color',newcol.ravel())
    me.color_attributes.active_color=att
    me.color_attributes.render_color_index=list(me.color_attributes).index(att)
    # new material
    mat=bpy.data.materials.get('K03_PatchSkin') or bpy.data.materials.new('K03_PatchSkin'); mat.use_nodes=True
    nt=mat.node_tree; nt.nodes.clear()
    out=nt.nodes.new('ShaderNodeOutputMaterial'); out.location=(400,0)
    bs=nt.nodes.new('ShaderNodeBsdfPrincipled'); bs.location=(80,0)
    attr=nt.nodes.new('ShaderNodeAttribute'); attr.attribute_name=cname; attr.location=(-260,80)
    nt.links.new(attr.outputs['Color'],bs.inputs['Base Color']); nt.links.new(bs.outputs['BSDF'],out.inputs['Surface'])
    bs.inputs['Roughness'].default_value=.55
    bs.inputs['Metallic'].default_value=0.0
    # ensure object has a slot for it
    if mat.name not in [s.material.name if s.material else '' for s in obj.material_slots]:
        obj.data.materials.append(mat)
    patslot=[i for i,s in enumerate(obj.material_slots) if s.material and s.material.name==mat.name][0]
    midx=np.empty(len(me.polygons),np.int32); me.polygons.foreach_get('material_index',midx); midx[patch]=patslot
    me.polygons.foreach_set('material_index',midx)
    me.update(); bpy.context.view_layer.update()
    report={'phase':'K03 new patch faces independent material via per-vertex original BaseColor samples; not final',
            'source':str(src),'sourceSha':sha(src),'patchFaces':len(patch),'patchVertices':len(pverts),
            'colorSamples':n_old_samples,'verticesWithColor':got,'patMaterial':mat.name,'materialSlot':int(patslot),
            'meanSampledColorLinear':np.mean(newcol[pverts,:3],axis=0).tolist(),
            'savedBlend':a.save_blend}
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    bpy.ops.wm.save_as_mainfile(filepath=a.save_blend,compress=True)
    report['savedBlendSha256']=sha(a.save_blend); Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('PATCH_VCOLOR',json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
