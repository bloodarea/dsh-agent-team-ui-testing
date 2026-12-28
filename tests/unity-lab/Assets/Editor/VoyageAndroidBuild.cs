using System.IO;
using UnityEditor.Android;
using UnityEngine;

// Only the debug variant gets the SDK. Keep its source in one place in the repository.
public sealed class VoyageAndroidBuild : IPostGenerateGradleAndroidProject
{
    public int callbackOrder => 100;
    public void OnPostGenerateGradleAndroidProject(string path)
    {
        var sdk = Path.GetFullPath(Path.Combine(Application.dataPath, "../../../targets/android/test-sdk"));
        var debug = Path.Combine(path, "src/debug");
        var java = Path.Combine(debug, "java/org/dsh/testing");
        Directory.CreateDirectory(java);
        foreach (var file in new[] {"DshProvider.java", "DshState.java"})
            File.Copy(Path.Combine(sdk, file), Path.Combine(java, file), true);
        File.Copy(Path.Combine(Application.dataPath, "Editor/VoyageBridge.java.txt"), Path.Combine(java, "VoyageBridge.java"), true);
        File.WriteAllText(Path.Combine(debug, "AndroidManifest.xml"), @"<manifest xmlns:android=""http://schemas.android.com/apk/res/android"">
  <application>
    <provider android:name=""org.dsh.testing.DshProvider"" android:authorities=""${applicationId}.dsh.test""
      android:exported=""true"" android:permission=""android.permission.DUMP"" />
  </application>
</manifest>");
    }
}
