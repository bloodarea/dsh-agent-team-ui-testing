using UnityEngine;
[System.Serializable] public class LabTruth { public LabBundle[] bundles; public string platform,unityVersion; public string brokenFile,brokenSha256; }
[System.Serializable] public class LabBundle { public string name,sha256; public string[] dependencies; public LabAsset[] assets; public long bytes; }
[System.Serializable] public class LabAsset { public string path,type; public int width,height; public float seconds; public string sourceFormat,encoding; public int sampleRate,channels,vertices,triangles,subMeshes,bones,particles; public long frames; }
public class VoyageConfig : ScriptableObject {public string[] ports; public int[] enemies;}
