"""Read-only material/node inventory for SKIN in the R8-04 baseline."""
import argparse, hashlib, json
from pathlib import Path
import sys
import bpy


def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--out',required=True)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    skin=bpy.data.objects['SKIN']; mats=[]
    seen=set()
    for slot in skin.material_slots:
        m=slot.material
        if m is None or m.name in seen: continue
        seen.add(m.name)
        nodes=[]; node_by=None
        for n in m.node_tree.nodes:
            d={'name':n.name,'type':n.bl_idname}
            img=getattr(n,'image',None)
            if img is not None:
                packed=img.packed_file
                d['image']={'name':img.name,'size':list(img.size),'filepath':img.filepath,
                            'packed':bool(packed),'packedSha':hashlib.sha256(packed.data).hexdigest() if packed else None,
                            'source':img.source,'colorspace':img.colorspace_settings.name}
            if n.type=='BSDF_PRINCIPLED':
                ins={}
                for s in n.inputs:
                    if s.is_linked:
                        ins[s.name]=[(l.from_node.name,l.from_socket.name) for l in s.links]
                d['principledLinkedInputs']=ins
            if n.type=='NORMAL_MAP':
                d['normalMap']={'strength':n.inputs.get('Strength').default_value if n.inputs.get('Strength') else None,
                                'space':n.space,'uvMap':n.uv_map,'linkedColor':bool(n.inputs.get('Color').is_linked)}
            if n.type=='TEX_IMAGE':
                d['linkedOutputs']=[(l.to_node.name,l.to_socket.name) for out in n.outputs for l in out.links]
            nodes.append(d)
        mats.append({'material':m.name,'slotCountNearby':1,'nodes':nodes,
                     'links':[(l.from_node.name,l.from_socket.name,l.to_node.name,l.to_socket.name) for l in m.node_tree.links]})
    report={'source':bpy.data.filepath,'skin':skin.name,'slots':[s.material.name if s.material else None for s in skin.material_slots],
            'materials':mats,'objectsUsingSameMaterial':{}}
    Path(args.out).write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('K03_MATERIALS',json.dumps({'slots':report['slots'],'materials':[m['material'] for m in mats],
          'nodeTypes':[[n['name'],n['type'],bool(n.get('image')),bool(n.get('principledLinkedInputs'))] for m in mats for n in m['nodes'] if n['type'] in ('TEX_IMAGE','NORMAL_MAP','BSDF_PRINCIPLED')]},ensure_ascii=False),flush=True)


if __name__=='__main__': main()
