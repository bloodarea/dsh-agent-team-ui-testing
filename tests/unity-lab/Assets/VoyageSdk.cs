using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Profiling;

public sealed partial class VoyageGame
{
#if UNITY_ANDROID && DEVELOPMENT_BUILD && !UNITY_EDITOR
    [Serializable] sealed class LabUpdate
    {
        public State game;
        public string action, bundle, gallery, catalogSha256;
        public int page, sample, cycle, reportSeq, loadedBundles;
        public bool busy, ok;
        public LabBundle loaded;
        public int handle;
        public List<Measurement> measurements = new List<Measurement>();
    }
    [Serializable] sealed class Measurement
    {
        public int instanceId;
        public long bytes;
    }
    AndroidJavaClass labBridge;
#endif
    void PublishLab(string action, string bundle = "", bool ok = true)
    {
#if UNITY_ANDROID && DEVELOPMENT_BUILD && !UNITY_EDITOR
        try {
            if(action == "start") labBridge = new AndroidJavaClass("org.dsh.testing.VoyageBridge");
            if(labBridge == null) return;
            var update = new LabUpdate {
                game=state, action=action, bundle=bundle, ok=ok, cycle=cycle, reportSeq=seq,
                gallery=previewIndex>=0 ? Galleries[previewIndex] : "", page=page,
                sample=previewIndex>=0 ? sample : -1, busy=busy, catalogSha256=reportHash ?? "",
                loadedBundles=loaded.Count
            };
            if(action == "load") {
                var pack=loaded[bundle];
                update.loaded=ordered.First(b=>b.name==bundle);
                update.handle=pack.handle.GetInstanceID();
                // Same ordinal order as Inspect(), including multiple sub-assets at a single path.
                foreach(var asset in pack.assets) update.measurements.Add(new Measurement {
                    instanceId=asset.GetInstanceID(), bytes=Profiler.GetRuntimeMemorySizeLong(asset)
                });
            }
            labBridge.CallStatic("publish", JsonUtility.ToJson(update));
        } catch(Exception e) {
            Debug.LogError("Voyage SDK failed: "+e);
        } finally {
            if(action=="stop"){ labBridge?.Dispose(); labBridge=null; }
        }
#endif
    }
}
