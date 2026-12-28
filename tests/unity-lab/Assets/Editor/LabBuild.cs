using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

public static class LabBuild
{
    private const string Root = "Assets/FogGenerated";
    private const string Stage = "Build/Android";
    private const string Streaming = "Assets/StreamingAssets/Android";
    private const string Boot = Root + "/Boot.unity";
    private static readonly string[] Groups = { "common", "characters", "equipment", "maps", "audio", "config" };

    [MenuItem("Fog Voyage/Build Android APK")]
    public static void Build()
    {
        ValidateTarget();
        if (!Application.isBatchMode && !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
        BuildBundles();
        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        var camera = new GameObject("Harbor", typeof(Camera), typeof(AudioListener)).GetComponent<Camera>();
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = new Color(0.04f, 0.12f, 0.17f);
        camera.orthographic = true;
        camera.transform.position = new Vector3(0,0,-10);
        camera.tag = "MainCamera";
        new GameObject("Fog Voyage").AddComponent<VoyageGame>();
        if (!EditorSceneManager.SaveScene(scene, Boot)) throw new IOException(Boot);
        PlayerSettings.productName = "雾海归航 Unity";
        PlayerSettings.Android.bundleVersionCode = 3;
        PlayerSettings.bundleVersion = "3.0";
        PlayerSettings.stripEngineCode = false;
        PlayerSettings.SetApplicationIdentifier(BuildTargetGroup.Android, "lab.offline.fogunity");
        PlayerSettings.Android.minSdkVersion = AndroidSdkVersions.AndroidApiLevel26;
        PlayerSettings.defaultInterfaceOrientation = UIOrientation.Portrait;
        PlayerSettings.SetScriptingBackend(BuildTargetGroup.Android, ScriptingImplementation.IL2CPP);
        PlayerSettings.Android.targetArchitectures = AndroidArchitecture.ARM64 | AndroidArchitecture.ARMv7;
        EditorUserBuildSettings.buildAppBundle = false;
        EditorUserBuildSettings.exportAsGoogleAndroidProject = false;
        var result = BuildPipeline.BuildPlayer(new BuildPlayerOptions {
            target = BuildTarget.Android, scenes = new[] { Boot }, locationPathName = "Build/FogUnity.apk",
            assetBundleManifestPath = Stage + "/Android.manifest", options = BuildOptions.StrictMode | BuildOptions.Development
        });
        if (result.summary.result != BuildResult.Succeeded)
            throw new InvalidOperationException("Android player build failed: " + result.summary.result);
        Debug.Log("Fog Voyage APK: " + result.summary.outputPath);
    }

    private static void ValidateTarget()
    {
        if (EditorUserBuildSettings.activeBuildTarget != BuildTarget.Android ||
            !BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Android, BuildTarget.Android))
            throw new InvalidOperationException("Install Android Build Support and open with -buildTarget Android.");
    }

    [MenuItem("Fog Voyage/Build Android bundles only")]
    public static void BuildBundles()
    {
        ValidateTarget();
        var paths = Generate();
        foreach (var extra in new[] { Actors.Generate(Root), WorldArt.Generate(Root), SoundArt.Generate(Root), MediaArt.Generate(Root) })
            foreach (var entry in extra) paths.Add(entry.Key, entry.Value.ToList());
        var names = paths.Keys.OrderBy(s => s, StringComparer.Ordinal).ToArray();
        AssetDatabase.SaveAssets();
        Directory.CreateDirectory(Stage);
        var map = names.Select(g => new AssetBundleBuild {
            assetBundleName = g, assetNames = paths[g].ToArray()
        }).ToArray();
        var manifest = BuildPipeline.BuildAssetBundles(Stage, map,
            BuildAssetBundleOptions.ChunkBasedCompression | BuildAssetBundleOptions.StrictMode |
            BuildAssetBundleOptions.ForceRebuildAssetBundle, BuildTarget.Android);
        if (manifest == null || !new HashSet<string>(names).SetEquals(manifest.GetAllAssetBundles()))
            throw new InvalidOperationException("Incomplete bundle set");
        var truth = new LabTruth {
            platform = "Android", unityVersion = Application.unityVersion, brokenFile = "broken.bundle",
            bundles = names.Select(g => {
                string file = Stage + "/" + g;
                return new LabBundle {
                    name = g, sha256 = Digest(file), bytes = new FileInfo(file).Length,
                    dependencies = manifest.GetDirectDependencies(g).OrderBy(s => s, StringComparer.Ordinal).ToArray(),
                    assets = paths[g].SelectMany(Describe).ToArray()
                };
            }).ToArray()
        };
        foreach (var group in truth.bundles)
            if ((group.name == "equipment" || group.name == "characters") && !group.dependencies.Contains("common"))
                throw new InvalidOperationException("Missing shared material dependency in " + group.name);
        var common = File.ReadAllBytes(Stage + "/common");
        File.WriteAllBytes(Stage + "/" + truth.brokenFile, common.Take(common.Length / 2).ToArray());
        truth.brokenSha256 = Digest(Stage + "/" + truth.brokenFile);
        File.WriteAllText(Stage + "/truth.json", JsonUtility.ToJson(truth, true));
        Directory.CreateDirectory(Streaming);
        if (File.Exists(Streaming + "/missing.bundle")) throw new IOException("Reserved missing fixture exists.");
        foreach (var name in names.Concat(new[] { truth.brokenFile, "truth.json" }))
            File.Copy(Stage + "/" + name, Streaming + "/" + name, true);
        LabMatrix.Build(map, truth);
        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
        Debug.Log("Unity AssetBundle truth: " + Path.GetFullPath(Stage + "/truth.json"));
    }

    private static string Digest(string file)
    {
        using (var sha = SHA256.Create())
        using (var stream = File.OpenRead(file))
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    private static IEnumerable<LabAsset> Describe(string path)
    {
        // A Sprite and its Texture2D share the importer path but not the type.
        UnityEngine.Object main = path.EndsWith(".png", StringComparison.Ordinal)
            ? AssetDatabase.LoadAssetAtPath<Texture2D>(path) : AssetDatabase.LoadMainAssetAtPath(path);
        if (main == null) throw new IOException(path);
        var item = new LabAsset { path = path.ToLowerInvariant(), type = main.GetType().Name };
        if (main is Texture2D tex)
        {
            item.type = "Texture2D";
            item.width = tex.width; item.height = tex.height; item.sourceFormat = tex.format.ToString();
        }
        if (main is AudioClip clip)
        {
            item.seconds = clip.length; item.sampleRate = clip.frequency; item.channels = clip.channels;
            item.sourceFormat = "WAV PCM16";
            item.encoding = ((AudioImporter)AssetImporter.GetAtPath(path)).defaultSampleSettings.compressionFormat.ToString();
        }
        if (main is Mesh mesh) {
            item.vertices = mesh.vertexCount; item.subMeshes = mesh.subMeshCount;
            for(int i=0;i<mesh.subMeshCount;i++) item.triangles += (int)mesh.GetIndexCount(i)/3;
            item.bones = mesh.bindposeCount;
        }
        if (main is GameObject go) {
            item.bones = go.GetComponentsInChildren<SkinnedMeshRenderer>(true).Sum(s=>s.bones.Length);
            item.particles = go.GetComponentsInChildren<ParticleSystem>(true).Length;
        }
        if (main is AnimationClip anim) item.seconds = anim.length;
        if (main is RuntimeAnimatorController) item.type = "RuntimeAnimatorController";
        if (main is SceneAsset) item.type = "Scene";
        if (main is UnityEngine.Video.VideoClip v) {
            item.seconds=(float)v.length; item.width=(int)v.width; item.height=(int)v.height; item.frames=(long)v.frameCount;
        }
        // Atlas packing removes the standalone UI source textures from the player bundle.
        if (!(main is Texture2D && path.StartsWith(Root+"/ui/", StringComparison.Ordinal))) yield return item;
        if (main is Texture2D && AssetDatabase.LoadAssetAtPath<Sprite>(path) is Sprite sprite)
            yield return new LabAsset { path = item.path, type = "Sprite", width = (int)sprite.rect.width, height = (int)sprite.rect.height };
    }

    private static Dictionary<string, List<string>> Generate()
    {
        var paths = Groups.ToDictionary(name => name, name => new List<string>());
        foreach (var group in Groups) Directory.CreateDirectory(Root + "/" + group);
        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
        string compass = Root + "/common/compass.png";
        LabArt.Image(compass, "common", 0, false);
        paths["common"].Add(compass);
        string materialPath = Root + "/common/tide.mat";
        var material = AssetDatabase.LoadAssetAtPath<Material>(materialPath);
        if (material == null)
        {
            material = new Material(Shader.Find("Sprites/Default"));
            AssetDatabase.CreateAsset(material, materialPath);
        }
        paths["common"].Add(materialPath);
        string configPath = Root + "/config/voyage.asset";
        var config = AssetDatabase.LoadAssetAtPath<VoyageConfig>(configPath);
        if (config == null)
        {
            config = ScriptableObject.CreateInstance<VoyageConfig>();
            AssetDatabase.CreateAsset(config, configPath);
        }
        config.ports = new[] { "沉钟渡", "盐骨礁", "无灯城" };
        config.enemies = new[] { 16, 28, 40 };
        EditorUtility.SetDirty(config);
        paths["config"].Add(configPath);
        var preview = EditorSceneManager.NewPreviewScene();
        try
        {
            for (int i = 0; i < 3; i++)
            {
                string sound = Root + "/audio/" + i + "bell.wav";
                LabArt.Chime(sound, i);
                paths["audio"].Add(sound);
                foreach (string group in new[] { "maps", "characters", "equipment" })
                {
                    string stem = Root + "/" + group + "/" + i + group;
                    string image = stem + ".png";
                    LabArt.Image(image, group, i, group != "maps");
                    paths[group].Add(image);
                    if (group == "maps") continue;
                    var instance = new GameObject(i + group);
                    SceneManager.MoveGameObjectToScene(instance, preview);
                    var renderer = instance.AddComponent<SpriteRenderer>();
                    renderer.sprite = AssetDatabase.LoadAssetAtPath<Sprite>(image);
                    renderer.sharedMaterial = material;
                    string prefabPath = stem + ".prefab";
                    if (renderer.sprite == null || PrefabUtility.SaveAsPrefabAsset(instance, prefabPath) == null)
                        throw new IOException(prefabPath);
                    UnityEngine.Object.DestroyImmediate(instance);
                    paths[group].Add(prefabPath);
                }
            }
        }
        finally { EditorSceneManager.ClosePreviewScene(preview); }
        return paths;
    }
}
