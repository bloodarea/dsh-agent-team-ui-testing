using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

// A low-poly harbor keeper in a brass diving suit. All geometry is in bind space.
public static class Actors
{
    const int Ink = 0, Oilskin = 1, Brass = 2, Glass = 3, Signal = 4, Ivory = 5;
    static readonly string[] Palette = { "142635", "177071", "E5A54D", "65E3D4", "DE523D", "FFE8BA" };

    sealed class Rig
    {
        public readonly GameObject actor = new GameObject("Keeper");
        public readonly List<Transform> bones = new List<Transform>();
        readonly List<Vector3> verts = new List<Vector3>();
        readonly List<Vector2> uv = new List<Vector2>();
        readonly List<BoneWeight> weights = new List<BoneWeight>();
        readonly List<int>[] faces = Palette.Select(_ => new List<int>()).ToArray();

        int Joint(string name, int parent, float x, float y, float z = 0)
        {
            var bone = new GameObject(name).transform;
            bone.SetParent(parent < 0 ? actor.transform : bones[parent], false);
            bone.position = new Vector3(x,y,z);
            bones.Add(bone);
            return bones.Count - 1;
        }

        // A tapered elliptical cross section with beveled ends. Duplicate the seam for UVs.
        void Shape(int bone, int color, float x, float y, float z, float rx, float height, float rz,
                   float taper = 1, float tilt = 0, int sides = 12, int blend = -1)
        {
            var rotation = Quaternion.Euler(tilt, 0, 0);
            float[] radii = {0, .78f, 1, taper, .78f*taper, 0};
            float[] levels = {0, 0, .16f, .84f, 1, 1};
            for (int j = 0; j < levels.Length; j++)
            {
                float v = levels[j];
                for (int k = 0; k <= sides; k++)
                {
                    float u = (float)k/sides, a = u * 2 * Mathf.PI;
                    var offset = new Vector3(rx*radii[j]*Mathf.Cos(a), height*(v-.5f), rz*radii[j]*Mathf.Sin(a));
                    int i = verts.Count;
                    verts.Add(new Vector3(x,y,z) + rotation * offset);
                    uv.Add(new Vector2(u,v));
                    float w = blend < 0 ? 0 : .48f*(1-v);
                    weights.Add(new BoneWeight {boneIndex0=bone, weight0=1-w, boneIndex1=Math.Max(blend,0), weight1=w});
                    if (k == 0 || j == 0) continue;
                    int p = i-sides-1;
                    if (j > 1) faces[color].AddRange(new[] {p-1,i-1,p});
                    if (j < levels.Length-1) faces[color].AddRange(new[] {p,i-1,i});
                }
            }
        }

        public Mesh Model()
        {
            int hip = Joint("Hip",-1,0,.88f);
            int chest = Joint("Chest",hip,0,1.02f);
            int head = Joint("Head",chest,0,1.56f);
            Shape(hip,Ink,0,.88f,0,.30f,.31f,.20f);
            Shape(chest,Oilskin,0,1.26f,0,.28f,.62f,.21f,1.20f,blend:hip);
            Shape(chest,Ink,0,1.01f,0,.31f,.116f,.24f);
            Shape(chest,Brass,0,1.01f,-.24f,.089f,.108f,.03f,sides:6);
            Shape(chest,Signal,0,1.53f,0,.38f,.17f,.30f,.89f);
            Shape(chest,Brass,0,1.63f,0,.33f,.085f,.28f);
            Shape(head,Brass,0,1.88f,0,.34f,.53f,.307f,.91f,sides:20);
            Shape(head,Ink,0,1.87f,-.24f,.273f,.188f,.219f,1,90,20);
            Shape(head,Glass,0,1.87f,-.326f,.221f,.063f,.174f,1,90,20);
            Shape(head,Ivory,-.086f,1.945f,-.36f,.065f,.015f,.029f,1,90);
            Shape(head,Ink,0,2.14f,0,.135f,.072f,.14f);
            Shape(head,Ivory,0,2.158f,-.096f,.074f,.121f,.067f,1,90);
            foreach (int s in new[] {-1,1})
            {
                string side = s < 0 ? "L" : "R";
                int arm = Joint(side+"Arm",chest,.395f*s,1.445f);
                int elbow = Joint(side+"Elbow",arm,.455f*s,1.154f);
                int thigh = Joint(side+"Thigh",hip,.169f*s,.847f);
                int shin = Joint(side+"Shin",thigh,.169f*s,.458f);
                Shape(head,Ink,s*.325f,1.86f,0,.069f,.238f,.109f);
                Shape(head,Brass,s*.346f,1.87f,0,.066f,.153f,.085f);
                Shape(chest,Brass,s*.155f,1.265f,.263f,.122f,.682f,.122f);
                Shape(chest,Ink,s*.155f,1.36f,.263f,.133f,.077f,.132f);
                Shape(chest,Ivory,s*.179f,1.303f,-.197f,.047f,.37f,.046f);
                Shape(chest,Brass,s*.179f,1.26f,-.203f,.058f,.057f,.056f);
                Shape(arm,Oilskin,s*.435f,1.306f,0,.099f,.37f,.122f,1.23f);
                Shape(arm,Brass,s*.412f,1.438f,0,.147f,.156f,.149f,.78f);
                Shape(elbow,Ink,s*.455f,1.144f,0,.107f,.153f,.106f);
                Shape(elbow,Oilskin,s*.455f,1.01f,-.025f,.104f,.242f,.112f,1.08f,9);
                Shape(elbow,Brass,s*.455f,.921f,-.04f,.113f,.074f,.114f);
                Shape(elbow,Ink,s*.455f,.82f,-.06f,.108f,.181f,.119f,.88f);
                Shape(elbow,Signal,s*.399f,.846f,-.156f,.051f,.103f,.051f);
                Shape(thigh,Oilskin,s*.169f,.658f,0,.123f,.451f,.144f,1.12f);
                Shape(shin,Ink,s*.169f,.32f,0,.134f,.398f,.134f);
                Shape(shin,Brass,s*.169f,.454f,-.094f,.109f,.135f,.082f);
                Shape(shin,Signal,s*.169f,.317f,0,.139f,.049f,.143f);
                Shape(shin,Ink,s*.169f,.113f,-.065f,.146f,.203f,.22f,.90f);
                Shape(shin,Brass,s*.169f,.033f,-.065f,.152f,.066f,.226f);
            }
            var mesh = new Mesh {name="KeeperSkin"};
            mesh.SetVertices(verts);
            mesh.SetUVs(0,uv);
            mesh.subMeshCount = faces.Length;
            for (int n=0;n<faces.Length;n++) mesh.SetTriangles(faces[n],n);
            mesh.boneWeights = weights.ToArray();
            mesh.bindposes = bones.Select(t=>t.worldToLocalMatrix * actor.transform.localToWorldMatrix).ToArray();
            mesh.RecalculateNormals();
            mesh.RecalculateBounds();
            return mesh;
        }
    }

    static AnimationClip Motion(string state, float duration, bool loop)
    {
        var clip = new AnimationClip {name=state, frameRate=30};
        void Keys(string bone, string property, params float[] values)
        {
            var curve = new AnimationCurve();
            for(int i=0;i<values.Length;i++) curve.AddKey(duration*i/(values.Length-1), values[i]);
            AnimationUtility.SetEditorCurve(clip, EditorCurveBinding.FloatCurve("Hip"+bone,typeof(Transform),property),curve);
        }
        const string x="localEulerAnglesRaw.x", y="localEulerAnglesRaw.y", h="m_LocalPosition.y";
        switch (state)
        {
            case "Idle":
                Keys("/Chest",x,0,-3,0,2,0);
                Keys("/Chest/Head",y,0,18,0,-18,0);
                Keys("/Chest/LArm/LElbow",x,9,21,9);
                break;
            case "Walk":
                Keys("",h,.84f,.88f,.84f,.88f,.84f);
                Keys("/LThigh",x,26,0,-26,4,26); Keys("/RThigh",x,-26,4,26,0,-26);
                Keys("/LThigh/LShin",x,-6,-3,-5,-48,-6); Keys("/RThigh/RShin",x,-5,-48,-6,-3,-5);
                Keys("/Chest/LArm",x,-24,0,24,0,-24); Keys("/Chest/RArm",x,24,0,-24,0,24);
                break;
            case "Attack":
                Keys("/Chest",y,0,-32,30,13,0);
                Keys("/Chest/RArm",x,0,38,87,69,0);
                Keys("/Chest/RArm/RElbow",x,0,105,2,42,0);
                Keys("/Chest/LArm/LElbow",x,0,85,72,0);
                break;
            case "Hit":
                Keys("/Chest",x,0,31,12,0); Keys("/Chest/Head",x,0,18,-9,0);
                break;
            case "Death":
                Keys("",h,.88f,.74f,.49f,.41f);
                Keys("/Chest",x,0,12,-29,-57);
                Keys("/Chest/Head",x,0,14,-18,-35);
                foreach(string side in new[]{"L","R"}) Keys("/"+side+"Thigh/"+side+"Shin",x,0,-41,-87,-94);
                break;
        }
        var settings=AnimationUtility.GetAnimationClipSettings(clip);
        settings.loopTime=loop;
        AnimationUtility.SetAnimationClipSettings(clip,settings);
        return clip;
    }

    public static Dictionary<string,string[]> Generate(string root)
    {
        string models=root+"/characters_3d/", motions=root+"/animations/";
        Directory.CreateDirectory(models);
        Directory.CreateDirectory(motions);
        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
        var modelPaths = new List<string>();
        var motionPaths = new List<string>();
        string controllerPath=motions+"Keeper.controller";
        if (AssetDatabase.LoadMainAssetAtPath(controllerPath)) AssetDatabase.DeleteAsset(controllerPath);
        var controller=AnimatorController.CreateAnimatorControllerAtPath(controllerPath);
        motionPaths.Add(controllerPath);
        var machine=controller.layers[0].stateMachine;
        var clips=new[]{Motion("Idle",3,true),Motion("Walk",1,true),Motion("Attack",.8f,false),Motion("Hit",.5f,false),Motion("Death",1.4f,false)};
        foreach (var clip in clips)
        {
            string path=motions+clip.name+".anim";
            AssetDatabase.CreateAsset(clip,path);
            motionPaths.Add(path);
            var state=machine.AddState(clip.name);
            state.motion=clip;
            if (clip.name=="Idle") machine.defaultState=state;
            if (clip.name=="Attack" || clip.name=="Hit")
            {
                var transition=state.AddTransition(machine.defaultState);
                transition.hasExitTime=true;
                transition.exitTime=.92f;
                transition.duration=.08f;
            }
        }
        var materials=new Material[Palette.Length];
        for(int i=0;i<materials.Length;i++)
        {
            string path=models+"Paint"+i+".mat";
            ColorUtility.TryParseHtmlString("#"+Palette[i],out var paint);
            var mat=new Material(Shader.Find("Standard")){color=paint};
            mat.SetFloat("_Glossiness",i==Brass || i==Glass ? .68f : .23f);
            mat.EnableKeyword("_EMISSION");
            mat.SetColor("_EmissionColor",paint*(i==Glass ? .86f : .36f));
            AssetDatabase.CreateAsset(mat,path);
            materials[i]=mat;
            modelPaths.Add(path);
        }
        AssetDatabase.SaveAssets();
        var preview=EditorSceneManager.NewPreviewScene();
        try
        {
            var rig=new Rig();
            SceneManager.MoveGameObjectToScene(rig.actor,preview);
            var mesh=rig.Model();
            string path=models+"KeeperSkin.asset";
            AssetDatabase.CreateAsset(mesh,path);
            modelPaths.Add(path);
            var renderer=rig.actor.AddComponent<SkinnedMeshRenderer>();
            renderer.sharedMesh=mesh;
            renderer.bones=rig.bones.ToArray();
            renderer.rootBone=rig.bones[0];
            renderer.sharedMaterials=materials;
            renderer.localBounds=new Bounds(new Vector3(0,.12f,0),Vector3.one*3.6f);
            rig.actor.AddComponent<Animator>().runtimeAnimatorController=controller;
            path=models+"Keeper.prefab";
            if (!PrefabUtility.SaveAsPrefabAsset(rig.actor,path)) throw new IOException(path);
            modelPaths.Add(path);
        }
        finally { EditorSceneManager.ClosePreviewScene(preview); }
        return new Dictionary<string,string[]> {{"characters_3d",modelPaths.ToArray()},{"animations",motionPaths.ToArray()}};
    }
}
