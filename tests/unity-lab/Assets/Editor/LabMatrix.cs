using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

public static class LabMatrix
{
    [Serializable] class Result {
        public string platform="Android", runner="Unity Editor", version=Application.unityVersion;
        public int rounds, bundles, assets, loads, inspections, unloads;
        public string[] variants;
    }
    static void Require(bool condition,string reason) { if(!condition) throw new InvalidDataException(reason); }
    public static void Build(AssetBundleBuild[] map,LabTruth truth)
    {
        var result=new Result {bundles=truth.bundles.Length,assets=truth.bundles.Sum(b=>b.assets.Length)};
        Require(new HashSet<string>(VoyageGame.All).SetEquals(map.Select(m=>m.assetBundleName)),"unexpected groups");
        var ordered=new List<LabBundle>();
        while(ordered.Count<truth.bundles.Length){
            var next=truth.bundles.FirstOrDefault(b=>!ordered.Contains(b)&&b.dependencies.All(d=>ordered.Any(o=>o.name==d)));
            Require(next!=null,"cyclic or missing dependency"); ordered.Add(next);
        }
        for(int round=0;round<5;round++){
            var stack=new Stack<AssetBundle>();
            try {
                foreach(var b in ordered){
                    var ab=AssetBundle.LoadFromFile("Build/Android/"+b.name);
                    Require(ab && ab.name==b.name,"failed to load "+b.name); stack.Push(ab);result.loads++;
                    var paths=ab.isStreamedSceneAssetBundle?ab.GetAllScenePaths():ab.GetAllAssetNames();
                    Require(new HashSet<string>(paths,StringComparer.OrdinalIgnoreCase).SetEquals(b.assets.Select(a=>a.path)),"inventory "+b.name+" "+string.Join(",",paths));
                    foreach(var a in b.assets){
                        if(a.type=="Scene") Require(ab.isStreamedSceneAssetBundle,a.path);
                        else {
                            var asset=a.type=="Sprite"?ab.LoadAssetWithSubAssets<Sprite>(a.path).FirstOrDefault():ab.LoadAsset(a.path,VoyageGame.AssetType(a.type));
                            Require(asset && VoyageGame.AssetType(a.type).IsInstanceOfType(asset),a.type+" "+a.path);
                            if(asset is Mesh m) Require(m.vertexCount==a.vertices && m.subMeshCount==a.subMeshes && m.bindposeCount==a.bones,a.path);
                            if(asset is AudioClip clip) Require(clip.channels==a.channels && clip.frequency==a.sampleRate && Math.Abs(clip.length-a.seconds)<0.05,a.path);
                            if(asset is Texture2D t) Require(t.width==a.width && t.height==a.height,a.path);
                            if(asset is GameObject go){
                                var copy=UnityEngine.Object.Instantiate(go);
                                try {
                                    Require(copy.GetComponentsInChildren<SkinnedMeshRenderer>(true).Sum(s=>s.bones.Length)==a.bones,a.path);
                                    Require(copy.GetComponentsInChildren<ParticleSystem>(true).Length==a.particles,a.path);
                                    if(a.bones>0) Require(copy.GetComponentInChildren<Animator>().runtimeAnimatorController!=null,a.path);
                                } finally { UnityEngine.Object.DestroyImmediate(copy); }
                            }
                        }
                        result.inspections++;
                    }
                }
            } finally { while(stack.Count>0){stack.Pop().Unload(true);result.unloads++;} }
            Require(!AssetBundle.GetAllLoadedAssetBundles().Any(ab=>VoyageGame.All.Contains(ab.name)),"still resident");result.rounds++;
        }
        result.variants=new[]{"lz4/maps","lzma/maps.ab","raw/maps.bundle"};
        var flags=new[]{BuildAssetBundleOptions.ChunkBasedCompression,BuildAssetBundleOptions.None,BuildAssetBundleOptions.UncompressedAssetBundle};
        for(int i=0;i<flags.Length;i++){
            string path="Build/Samples/"+result.variants[i];string dir=Path.GetDirectoryName(path);Directory.CreateDirectory(dir);
            var sample=map.Single(m=>m.assetBundleName=="maps"); sample.assetBundleName=Path.GetFileName(path);
            Require(BuildPipeline.BuildAssetBundles(dir,new[]{sample},flags[i]|BuildAssetBundleOptions.StrictMode|BuildAssetBundleOptions.ForceRebuildAssetBundle, BuildTarget.Android)!=null,path);
            var ab=AssetBundle.LoadFromFile(path);Require(ab,path);
            try {Require(ab.LoadAllAssets<Texture2D>().Length==3,path);} finally {ab.Unload(true);}
        }
        File.WriteAllText("Build/editor-check.json",JsonUtility.ToJson(result,true));
        Debug.Log("Editor load matrix complete: "+result.inspections);
    }
}
