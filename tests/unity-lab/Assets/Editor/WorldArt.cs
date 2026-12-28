using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

// All source geometry and maps are generated locally in editor space, Y up.
public static class WorldArt
{
    sealed class Hull
    {
        readonly List<Vector3> vertices = new List<Vector3>();
        readonly List<Vector2> uv = new List<Vector2>();
        readonly List<int>[] faces;
        public Hull(int slots) { faces = Enumerable.Range(0, slots).Select(_ => new List<int>()).ToArray(); }
        void Tri(int slot, Vector3 a, Vector3 b, Vector3 c, bool other = false)
        {
            int i = vertices.Count;
            vertices.Add(a); vertices.Add(b); vertices.Add(c);
            uv.Add(Vector2.zero); uv.Add(other ? Vector2.one : Vector2.up); uv.Add(other ? Vector2.right : Vector2.one);
            faces[slot].Add(i); faces[slot].Add(i+1); faces[slot].Add(i+2);
        }
        // Tapered elliptical rings. Each triangle owns its normals to preserve sharp facets.
        public void Ring(int slot, float y, float height, float xRadius, float zRadius, float taper = 1, int sides = 8, float x = 0, float z = 0)
        {
            Vector3 bottom = new Vector3(x, y, z), top = bottom + Vector3.up * height;
            Vector3 Edge(int i) {
                float angle = (i + .5f) * Mathf.PI * 2 / sides;
                return new Vector3(Mathf.Cos(angle)*xRadius, 0, Mathf.Sin(angle)*zRadius);
            }
            for (int i = 0; i < sides; i++) {
                var a = Edge(i); var b = Edge(i+1);
                Tri(slot, bottom+a, top+a*taper, top+b*taper);
                Tri(slot, bottom+a, top+b*taper, bottom+b, true);
                Tri(slot, bottom, bottom+a, bottom+b);
                Tri(slot, top, top+b*taper, top+a*taper);
            }
        }
        public Mesh Finish(string name)
        {
            var mesh = new Mesh { name = name };
            mesh.SetVertices(vertices); mesh.SetUVs(0, uv); mesh.subMeshCount = faces.Length;
            for (int i = 0; i < faces.Length; i++) {
                if (faces[i].Count == 0) throw new InvalidDataException(name + " empty material slot");
                mesh.SetTriangles(faces[i], i);
            }
            mesh.RecalculateNormals(); mesh.RecalculateTangents(); mesh.RecalculateBounds();
            return mesh;
        }
    }

    const string Surface = @"Shader ""FogVoyage/GlazedHarbor"" {
 Properties {
  _MainTex (""Grain"",2D) = ""white"" {}
  _Color (""Enamel"",Color) = (1,1,1,1)
  _Relief (""Normal RGB"",2D) = ""gray"" {}
  _Metal (""Metal mask"",2D) = ""white"" {}
  _Glow (""Glow"",Float) = 0
 }
 SubShader { Tags { ""RenderType""=""Opaque"" } Pass {
 CGPROGRAM
 #pragma vertex vert
 #pragma fragment frag
 #include ""UnityCG.cginc""
 sampler2D _MainTex, _Relief, _Metal;
 float4 _Color; float _Glow;
 struct OutV { float4 pos:SV_POSITION; float2 uv:TEXCOORD0; float3 n:TEXCOORD1; float3 t:TEXCOORD2; float3 b:TEXCOORD3; float3 view:TEXCOORD4; };
 OutV vert(appdata_full v) {
   OutV o; o.pos=UnityObjectToClipPos(v.vertex); o.uv=v.texcoord.xy;
   o.n=UnityObjectToWorldNormal(v.normal); o.t=UnityObjectToWorldDir(v.tangent.xyz);
   o.b=cross(o.n,o.t)*v.tangent.w*unity_WorldTransformParams.w;
   o.view=WorldSpaceViewDir(v.vertex); return o;
 }
 float4 frag(OutV v):SV_Target {
   float2 d=tex2D(_Relief,v.uv).rg*2-1;
   float3 n=normalize(v.n+v.t*d.x+v.b*d.y);
   float3 l=normalize(float3(-.45,.8,-.36));
   float3 col=tex2D(_MainTex,v.uv).rgb*_Color.rgb;
   float shine=pow(saturate(dot(n,normalize(normalize(v.view)+l))),18)*tex2D(_Metal,v.uv).r;
   return float4(col*(.51+.49*saturate(dot(n,l))+_Glow)+float3(.32,.28,.16)*shine,1);
 }
 ENDCG
 } } }";

    static Texture2D Map(string path, int kind, TextureImporterFormat format)
    {
        const int size = 512;
        var tex = new Texture2D(size, size, TextureFormat.RGBA32, false);
        var pixels = new Color32[size*size];
        for (int y=0; y<size; y++) for (int x=0; x<size; x++) {
            float u=x/(float)size, v=y/(float)size;
            float a = 2*Mathf.PI*(7*u+2*v), b=2*Mathf.PI*(v*17-u*3);
            float w = Mathf.Sin(a+Mathf.Sin(b)*.45f);
            float grain = Mathf.PerlinNoise(u*29, v*29);
            float tone = .84f + .09f*w + .07f*grain;
            if (kind==0) pixels[y*size+x]=new Color(tone,tone,tone,1);
            if (kind==1) pixels[y*size+x]=new Color(.5f+.08f*Mathf.Cos(a),.5f+.06f*Mathf.Sin(b),.99f,1);
            if (kind==2) pixels[y*size+x]=new Color(.3f+.6f*grain,0,0,1);
            if (kind==3) {
                float opacity = Mathf.Clamp01(1-4*((u-.5f)*(u-.5f)+(v-.5f)*(v-.5f)));
                pixels[y*size+x]=new Color(1,.96f,.72f,opacity*opacity);
            }
        }
        tex.SetPixels32(pixels); tex.Apply(); File.WriteAllBytes(path,tex.EncodeToPNG()); Object.DestroyImmediate(tex);
        AssetDatabase.ImportAsset(path,ImportAssetOptions.ForceSynchronousImport | ImportAssetOptions.ForceUpdate);
        var importer=(TextureImporter)AssetImporter.GetAtPath(path);
        importer.textureType=TextureImporterType.Default; importer.sRGBTexture=kind==0 || kind==3;
        importer.alphaSource=kind==3 ? TextureImporterAlphaSource.FromInput : TextureImporterAlphaSource.None;
        importer.wrapMode=kind==3 ? TextureWrapMode.Clamp : TextureWrapMode.Repeat;
        importer.mipmapEnabled=true;
        var options=importer.GetPlatformTextureSettings("Android");
        options.name="Android"; options.overridden=true; options.maxTextureSize=size; options.format=format;
        importer.SetPlatformTextureSettings(options); importer.SaveAndReimport();
        return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
    }

    public static Dictionary<string,string[]> Generate(string root)
    {
        var groups=new[]{"equipment_3d","environment","effects","materials","textures","scenes"}.ToDictionary(k=>k,k=>new List<string>());
        foreach(var key in groups.Keys) Directory.CreateDirectory(root+"/"+key);
        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
        string Add(string group,string file) {
            string path=root+"/"+group+"/"+file; groups[group].Add(path); return path;
        }
        T Store<T>(string group,string file,T source) where T:Object {
            string path=Add(group,file);
            T old=AssetDatabase.LoadAssetAtPath<T>(path);
            if (!old) { AssetDatabase.CreateAsset(source,path); return source; }
            EditorUtility.CopySerialized(source,old); EditorUtility.SetDirty(old); Object.DestroyImmediate(source); return old;
        }
        var grain=Map(Add("textures","PearlGrain.png"),0,TextureImporterFormat.ETC2_RGB4);
        var normal=Map(Add("textures","RippleNormal.png"),1,TextureImporterFormat.RGB24);
        var metal=Map(Add("textures","PatinaMetal.png"),2,TextureImporterFormat.ASTC_6x6);
        var glow=Map(Add("textures","Firefly.png"),3,TextureImporterFormat.RGBA32);
        string shaderPath=Add("materials","GlazedHarbor.shader");
        File.WriteAllText(shaderPath,Surface); AssetDatabase.ImportAsset(shaderPath,ImportAssetOptions.ForceSynchronousImport | ImportAssetOptions.ForceUpdate);
        var shader=AssetDatabase.LoadAssetAtPath<Shader>(shaderPath);
        if (!shader || ShaderUtil.ShaderHasError(shader)) throw new InvalidDataException(shaderPath);
        Material Glaze(string name,string hex,float emission=0) {
            if(!ColorUtility.TryParseHtmlString("#"+hex,out var color)) throw new FormatException(hex);
            var material=new Material(shader){ name=name,color=color,mainTexture=grain };
            material.SetTexture("_Relief",normal); material.SetTexture("_Metal",metal); material.SetFloat("_Glow",emission);
            return Store("materials",name+".mat",material);
        }
        var ivory=Glaze("Sail","FFF5D3"); var garnet=Glaze("Lacquer","D14D35"); var teal=Glaze("Cypress","248573");
        var wood=Glaze("Hull","713D32"); var brass=Glaze("Brass","FFB84B"); var slate=Glaze("Basalt","38485E");
        var aqua=Glaze("Channel","247D97"); var light=Glaze("Beacon","FFDB69",.95f);
        var mist=Store("materials","Sparks.mat",new Material(Shader.Find("Sprites/Default")){name="Sparks",mainTexture=glow});
        GameObject Save(string group,GameObject obj) {
            string path=Add(group,obj.name+".prefab");
            var prefab=PrefabUtility.SaveAsPrefabAsset(obj,path); Object.DestroyImmediate(obj);
            if(!prefab) throw new IOException(path); return prefab;
        }
        GameObject Model(string group,string name,Hull body,params Material[] slots) {
            var mesh=Store(group,name+".asset",body.Finish(name));
            if(mesh.subMeshCount!=slots.Length) throw new InvalidDataException(name);
            var obj=new GameObject(name,typeof(MeshFilter),typeof(MeshRenderer));
            obj.GetComponent<MeshFilter>().sharedMesh=mesh; obj.GetComponent<MeshRenderer>().sharedMaterials=slots;
            return Save(group,obj);
        }
        var sword=new Hull(3);
        sword.Ring(0,0,.14f,.15f,.12f,.85f); sword.Ring(1,.14f,.53f,.078f,.078f);
        sword.Ring(0,.67f,.12f,.52f,.16f,.79f); sword.Ring(2,.79f,1.43f,.17f,.055f,.86f,6);
        sword.Ring(2,2.22f,.36f,.1462f,.0473f,.01f,6);
        Model("equipment_3d","TideBlade",sword,brass,wood,ivory);
        var chest=new Hull(3);
        chest.Ring(0,0,.61f,1.13f,.64f,1,4); chest.Ring(1,.61f,.28f,1.15f,.67f,.78f,4);
        foreach(float y in new[]{.08f,.57f}) chest.Ring(2,y,.085f,1.17f,.68f,1,4);
        chest.Ring(2,.43f,.25f,.14f,.09f,1,4,0,-.46f);
        Model("equipment_3d","CoinChest",chest,wood,garnet,brass);
        var shore=new Hull(3);
        shore.Ring(0,-1,1.16f,3.4f,2.55f,.84f,12); shore.Ring(1,.16f,.21f,2.86f,2.15f,.94f,12);
        shore.Ring(2,.37f,.12f,2.69f,2.02f,.89f,12);
        var island=Model("environment","Reef",shore,slate,brass,teal);
        var tower=new Hull(4);
        for(int i=0;i<4;i++) tower.Ring(i%2,i*.67f,.67f,.69f-i*.065f,.69f-i*.065f,(.625f-i*.065f)/(.69f-i*.065f),12);
        tower.Ring(2,2.68f,.16f,.68f,.68f,1,12); tower.Ring(3,2.84f,.59f,.41f,.41f,1,12);
        tower.Ring(1,3.43f,.45f,.66f,.66f,.075f,12); tower.Ring(2,3.88f,.29f,.04f,.04f);
        for(int i=0;i<6;i++) tower.Ring(2,2.84f,.59f,.035f,.035f,1,5,.425f*Mathf.Cos(i*Mathf.PI/3),.425f*Mathf.Sin(i*Mathf.PI/3));
        var beacon=Model("environment","LightHouse",tower,ivory,garnet,slate,light);
        var tree=new Hull(2); tree.Ring(0,0,1,.11f,.11f,.73f);
        for(int i=0;i<3;i++) tree.Ring(1,.38f+i*.45f,.97f,.63f-.098f*i,.63f-.098f*i,.018f,7);
        var pine=Model("environment","Pine",tree,wood,teal);
        var boat=new Hull(4); boat.Ring(0,-.21f,.55f,1.19f,.43f,1.42f,10); boat.Ring(1,.34f,.08f,1.7f,.62f,1,10);
        boat.Ring(0,.42f,2.23f,.047f,.047f); boat.Ring(2,.6f,1.93f,.77f,.11f,.025f,6,.18f);
        boat.Ring(3,2.39f,.24f,.32f,.039f,.85f,4,-.21f);
        var skiff=Model("environment","DawnSail",boat,wood,brass,ivory,garnet);
        var water=new Hull(1); water.Ring(0,-.21f,.21f,11,10,1,32);
        var sea=Model("environment","Bay",water,aqua);
        var sparks=new GameObject("LanternMotes"); var ps=sparks.AddComponent<ParticleSystem>();
        ps.Stop(true,ParticleSystemStopBehavior.StopEmittingAndClear);
        var main=ps.main; main.loop=true; main.playOnAwake=true; main.startLifetime=2.4f; main.startSize=.14f; main.startSpeed=.47f;
        main.startColor=new ParticleSystem.MinMaxGradient(new Color(1,.42f,.08f),new Color(1,.96f,.54f));
        var emission=ps.emission; emission.rateOverTime=19;
        var shape=ps.shape; shape.shapeType=ParticleSystemShapeType.Sphere; shape.radius=.54f;
        var fade=ps.colorOverLifetime; fade.enabled=true;
        var grad=new Gradient(); grad.SetKeys(new[]{new GradientColorKey(Color.white,0),new GradientColorKey(Color.yellow,1)},new[]{new GradientAlphaKey(0,0),new GradientAlphaKey(1,.23f),new GradientAlphaKey(0,1)}); fade.color=grad;
        sparks.GetComponent<ParticleSystemRenderer>().sharedMaterial=mist;
        var fireflies=Save("effects",sparks);
        AssetDatabase.SaveAssets();
        var scene=EditorSceneManager.NewScene(NewSceneSetup.EmptyScene,NewSceneMode.Single);
        try {
            void Place(GameObject asset,float x,float y,float z,float scale=1,float angle=0) {
                var instance=(GameObject)PrefabUtility.InstantiatePrefab(asset,scene);
                instance.transform.SetPositionAndRotation(new Vector3(x,y,z),Quaternion.Euler(0,angle,0));
                instance.transform.localScale=Vector3.one*scale;
            }
            Place(sea,0,0,0); Place(island,-.68f,0,.84f); Place(beacon,-.5f,.49f,1); Place(fireflies,-.5f,3.6f,1);
            Place(pine,-2,.49f,.4f,.88f); Place(pine,-1.45f,.49f,-.16f,.51f); Place(pine,.56f,.49f,1.41f,.7f);
            Place(skiff,1.23f,0,-1.98f,.78f,-14); Place(island,3.9f,0,2.25f,.42f,37); Place(pine,3.95f,.2058f,2.25f,.67f);
            var cam=new GameObject("HarborLens",typeof(Camera)).GetComponent<Camera>();
            cam.depth=2; cam.clearFlags=CameraClearFlags.SolidColor; cam.backgroundColor=new Color(.075f,.14f,.22f);
            cam.orthographic=true; cam.orthographicSize=7.3f; cam.transform.position=new Vector3(5,6,-13); cam.transform.LookAt(new Vector3(0,1.58f,0));
            string path=Add("scenes","LanternHarbor.unity");
            if(!EditorSceneManager.SaveScene(scene,path)) throw new IOException(path);
        } finally { EditorSceneManager.NewScene(NewSceneSetup.EmptyScene,NewSceneMode.Single); }
        return groups.ToDictionary(k=>k.Key,k=>k.Value.ToArray());
    }
}
