using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.Profiling;
using UObject = UnityEngine.Object;

// APK assets are inside a jar. All reads use UnityWebRequest, including on desktop.
public sealed partial class VoyageGame : MonoBehaviour
{
    const string SaveKey = "fog-voyage-v1";
    const string ReportFile = "voyage-report.json";
    public static readonly string[] All = "common config maps audio characters equipment characters_3d animations equipment_3d environment effects materials textures scenes audio_bgm audio_sfx audio_voice ui fonts video data".Split(' ');
    static readonly string[] Ports = { "沉钟渡", "盐骨礁", "无灯城", "归航" };
    static readonly string[] Monsters = { "锈甲蟹", "潮骨猎手", "守夜巨像" };
    static readonly string[] Stories = {
        "一只铜钟在海底敲响。拾起甲板上的半张海图，去找两枚航标碎片。",
        "海面升起一排白骨般的盐柱。有人藏在礁石后，用你的声音轻唱。",
        "守灯人最后一封信上写着，等三道光连成一线，失踪的船就能回家。",
        "第三盏灯亮起。船影一艘接一艘穿过雾幕，钟声从陆地传来。" };

    [Serializable] sealed class State
    {
        public int hp = 60, energy = 10, gold = 30, potions = 2, level = 1, stage, enemy, shards, turns;
        public bool Valid() => hp >= 1 && hp <= 60 && energy >= 0 && energy <= 10 && gold >= 0 && potions >= 0 &&
            level >= 1 && level <= 5 && stage >= 0 && stage <= 3 && enemy >= 0 && enemy <= 40 &&
            (stage < 3 || enemy == 0) && shards >= 0 && turns >= 0;
    }
    [Serializable] sealed class Entry
    {
        public int seq, cycle;
        public string utc, action, bundle, path, type, detail;
        public bool ok;
        public long allocatedBytes;
        public string[] loaded;
    }
    [Serializable] sealed class VoyageReport
    {
        public string utc, catalogSha256;
        public Entry[] events;
        public int dropped;
    }
    sealed class Pack
    {
        public AssetBundle handle;
        public List<UObject> assets = new List<UObject>();
        public List<GameObject> instances = new List<GameObject>();
    }
    readonly Dictionary<string, Pack> loaded = new Dictionary<string, Pack>();
    readonly List<LabBundle> ordered = new List<LabBundle>();
    readonly Queue<Entry> history = new Queue<Entry>();
    State state = new State();
    AudioSource sound;
    Font font;
    string reportHash, brokenHash, notice = "靠岸后，可以在船舱升级潮刃。", status = "读取航图…";
    int page, seq, cycle;
    bool busy, ready, confirmReset;
    float time;
    string Utc() => DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture);
    static string Digest(byte[] bytes)
    {
        using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }
    static bool Equal(string a, string b) => String.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    void Record(string action, bool ok, string detail = "", string bundle = "", string path = "", string type = "")
    {
        var names = AssetBundle.GetAllLoadedAssetBundles().Select(b => b.name).OrderBy(s => s, StringComparer.Ordinal).ToArray();
        if (history.Count == 2048) history.Dequeue();
        history.Enqueue(new Entry { seq = ++seq, cycle = cycle, utc = Utc(), action = action, ok = ok, detail = detail,
            bundle = bundle, path = path, type = type, allocatedBytes = Profiler.GetTotalAllocatedMemoryLong(), loaded = names });
        if(action != "asset" && action != "digest") PublishLab(action, bundle, ok);
    }
    void Export()
    {
        string file = Path.Combine(Application.persistentDataPath, ReportFile);
        try {
            var report = new VoyageReport { utc = Utc(), catalogSha256 = reportHash, dropped = seq - history.Count, events = history.ToArray() };
            File.WriteAllText(file, JsonUtility.ToJson(report, true));
            status = "已写入 " + ReportFile + "   ·   " + history.Count + " 条";
            Debug.Log("Voyage report: " + file);
        } catch (Exception ex) { status = "导出失败 · " + ex.Message; }
    }
    void Start()
    {
        sound = gameObject.AddComponent<AudioSource>();
        sound.playOnAwake = false;
        font = Font.CreateDynamicFontFromOSFont(new[] { "Noto Sans CJK SC", "Noto Sans SC", "Microsoft YaHei", "PingFang SC", "Arial" }, 36);
        try {
            var previous = JsonUtility.FromJson<State>(PlayerPrefs.GetString(SaveKey, ""));
            if (previous != null && previous.Valid()) state = previous;
        } catch (Exception ex) { Record("save", false, ex.Message); }
        PublishLab("start");
        Run(Boot());
    }
    void Save() { PlayerPrefs.SetString(SaveKey, JsonUtility.ToJson(state)); PlayerPrefs.Save(); PublishLab("save"); }
    void Update()
    {
        if (busy || !ready || state.stage == 3 || state.energy == 10) return;
        time += Time.unscaledDeltaTime;
        if (time >= 5f) { state.energy++; time = 0; Save(); }
    }
    void OnDestroy()
    {
        StopAllCoroutines();
        foreach (var item in ordered.AsEnumerable().Reverse()) Drop(item.name);
        PublishLab("stop");
        if (font) Destroy(font);
    }
    // Flatten nested enumerators so any IO/manifest/Unity failure releases the busy flag.
    void Run(IEnumerator task) { if (!busy) StartCoroutine(Guard(task)); }
    IEnumerator Guard(IEnumerator task)
    {
        busy = true;
        var stack = new Stack<IEnumerator>();
        stack.Push(task);
        try {
            while (stack.Count != 0) {
                object next;
                try {
                    var top = stack.Peek();
                    if (!top.MoveNext()) { (stack.Pop() as IDisposable)?.Dispose(); continue; }
                    next = top.Current;
                } catch (Exception ex) {
                    status = "资源错误 · " + ex.Message;
                    Record("error", false, ex.Message);
                    page = 2;
                    break;
                }
                if (next is IEnumerator nested) stack.Push(nested);
                else yield return next;
            }
        } finally {
            while (stack.Count > 0) (stack.Pop() as IDisposable)?.Dispose();
            busy = false; cycle = 0;
            PublishLab("idle");
        }
    }
    IEnumerator Read(string file, Action<byte[]> accept, bool missingTest = false)
    {
        string root = Application.streamingAssetsPath;
        if (!root.Contains("://")) root = new Uri(root).AbsoluteUri;
        using (var req = UnityWebRequest.Get(root.TrimEnd('/') + "/Android/" + file)) {
            req.timeout = 15;
            yield return req.SendWebRequest();
            if (missingTest) {
                // Android jar readers report a file error rather than HTTP 404.
                bool rejected = req.result != UnityWebRequest.Result.Success &&
                    (req.responseCode == 404 || req.responseCode == 0 && !String.IsNullOrEmpty(req.error) &&
                     req.error.IndexOf("timed out", StringComparison.OrdinalIgnoreCase) < 0);
                Record("missing", rejected, req.result + " " + req.responseCode + " " + req.error, "", file);
                status = rejected ? "缺失样本读取失败，已拦截。" : "结果不符或无法判定，请查看报告。";
                yield break;
            }
            if (req.result != UnityWebRequest.Result.Success) throw new IOException(file + " · " + req.error);
            accept(req.downloadHandler.data);
        }
    }
    IEnumerator Boot()
    {
        ready = false;
        byte[] bytes = null;
        yield return Read("truth.json", data => bytes = data);
        var truth = JsonUtility.FromJson<LabTruth>(System.Text.Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF'));
        var byName = truth.bundles.ToDictionary(b => b.name);
        if (byName.Count != All.Length || !All.All(byName.ContainsKey)) throw new InvalidDataException("资源目录不完整");
        var pending = new HashSet<string>(All);
        ordered.Clear();
        while (pending.Count > 0) {
            var next = All.FirstOrDefault(n => pending.Contains(n) && byName[n].dependencies.All(d => byName.ContainsKey(d) && !pending.Contains(d)));
            if (next == null) throw new InvalidDataException("依赖环或缺失依赖");
            ordered.Add(byName[next]); pending.Remove(next);
        }
        brokenHash = truth.brokenSha256;
        reportHash = Digest(bytes);
        Record("catalog", true, reportHash);
        ready = true;
        yield return Route();
    }
    IEnumerator Missing()
    {
        // Confirm that the same container can still serve a known good asset.
        byte[] control = null;
        yield return Read("truth.json", data => control = data);
        if (!Equal(reportHash, Digest(control))) throw new InvalidDataException("无法核对正常对照");
        yield return Read("missing.bundle", null, true);
    }
    IEnumerator Broken()
    {
        byte[] bytes = null;
        yield return Read("broken.bundle", data => bytes = data);
        var hash = Digest(bytes);
        bool caught = Equal(hash, brokenHash) && !Equal(hash, ordered.First(b => b.name == "common").sha256);
        Record("corrupt", caught, hash, "common", "broken.bundle");
        status = caught ? "截断样本摘要不符，已在加载前拦截。" : "样本与预设不符，无法判定。";
    }
    public static Type AssetType(string type)
    {
        switch (type) {
            case "Texture2D": return typeof(Texture2D);
            case "Sprite": return typeof(Sprite);
            case "Material": return typeof(Material);
            case "GameObject": return typeof(GameObject);
            case "AudioClip": return typeof(AudioClip);
            case "VoyageConfig": return typeof(VoyageConfig);
            case "Shader": return typeof(Shader);
            case "Mesh": return typeof(Mesh);
            case "AnimationClip": return typeof(AnimationClip);
            case "RuntimeAnimatorController": return typeof(RuntimeAnimatorController);
            case "VideoClip": return typeof(UnityEngine.Video.VideoClip);
            case "SpriteAtlas": return typeof(UnityEngine.U2D.SpriteAtlas);
            case "Font": return typeof(Font);
            case "TextAsset": return typeof(TextAsset);
            default: throw new InvalidDataException("未知类型 " + type);
        }
    }
    void Inspect(LabBundle item, Pack pack)
    {
        if (pack.handle.isStreamedSceneAssetBundle) {
            var scenePaths = pack.handle.GetAllScenePaths();
            foreach(var a in item.assets) {
                bool found = scenePaths.Any(p=>Equal(p,a.path));
                Record("asset", found, "scene path", item.name,a.path,a.type);
                if(!found) throw new InvalidDataException(a.path);
            }
            return;
        }
        var paths = new HashSet<string>(pack.handle.GetAllAssetNames(), StringComparer.OrdinalIgnoreCase);
        if (!paths.SetEquals(item.assets.Select(a => a.path))) throw new InvalidDataException(item.name + " · 名称列表不一致");
        foreach (var a in item.assets.OrderBy(a => a.path, StringComparer.Ordinal)) {
            var asset = a.type == "Sprite" ? pack.handle.LoadAssetWithSubAssets<Sprite>(a.path).FirstOrDefault() :
                pack.handle.LoadAsset(a.path, AssetType(a.type));
            bool ok = asset && AssetType(a.type).IsInstanceOfType(asset);
            int w = 0, h = 0;
            float seconds = 0;
            if (asset is Texture2D t) { w = t.width; h = t.height; }
            if (asset is AnimationClip anim) seconds=anim.length;
            if (asset is UnityEngine.Video.VideoClip v) { seconds=(float)v.length; w=(int)v.width; h=(int)v.height; }
            if (asset is Mesh mesh) ok &= mesh.vertexCount==a.vertices && mesh.subMeshCount==a.subMeshes && mesh.bindposeCount==a.bones;
            if (asset is Sprite s) { w = Mathf.RoundToInt(s.rect.width); h = Mathf.RoundToInt(s.rect.height); }
            if (asset is AudioClip c) {
                seconds = c.length;
                if (a.sampleRate > 0) ok &= a.sampleRate == c.frequency;
                if (a.channels > 0) ok &= a.channels == c.channels;
            }
            if (asset is VoyageConfig cfg) ok &= cfg.ports.SequenceEqual(Ports.Take(3)) && cfg.enemies.SequenceEqual(new[] {16,28,40});
            if (asset is GameObject prefab) {
                var instance = Instantiate(prefab, transform);
                instance.SetActive(false);
                pack.instances.Add(instance);
                var renderer = instance.GetComponent<SpriteRenderer>();
                if(item.name=="characters" || item.name=="equipment") ok &= renderer && renderer.sprite;
                ok &= instance.GetComponentsInChildren<SkinnedMeshRenderer>(true).Sum(skin=>skin.bones.Length)==a.bones;
                ok &= instance.GetComponentsInChildren<ParticleSystem>(true).Length==a.particles;
            }
            if (a.width > 0) ok &= w == a.width;
            if (a.height > 0) ok &= h == a.height;
            if (a.seconds > 0) ok &= Mathf.Abs(seconds - a.seconds) < 0.05f;
            Record("asset", ok, w + "x" + h + " · " + seconds.ToString("F3", CultureInfo.InvariantCulture) + "s", item.name, a.path, a.type);
            if (!ok) throw new InvalidDataException(a.path + " · 类型或元数据不符");
            pack.assets.Add(asset);
        }
    }
    IEnumerator Load(LabBundle item)
    {
        status = "正在载入 " + item.name;
        byte[] bytes = null;
        yield return Read(item.name, data => bytes = data);
        var hash = Digest(bytes);
        bool valid = bytes.LongLength == item.bytes && Equal(hash, item.sha256);
        Record("digest", valid, hash, item.name);
        if (!valid) throw new InvalidDataException(item.name + " · 文件摘要不符");
        var request = AssetBundle.LoadFromMemoryAsync(bytes);
        bytes = null;
        yield return request;
        var pack = new Pack { handle = request.assetBundle };
        if (!pack.handle) throw new InvalidDataException(item.name + " · 无法加载");
        loaded.Add(item.name, pack);
        try { Inspect(item, pack); }
        catch { Drop(item.name); throw; }
        Record("load", true, pack.assets.Count + " assets", item.name);
    }
    void Drop(string name)
    {
        if (!loaded.TryGetValue(name, out var pack)) return;
        if (name == "audio" && sound) { sound.Stop(); sound.clip = null; }
        foreach (var go in pack.instances) if (go) Destroy(go);
        pack.instances.Clear(); pack.assets.Clear();
        if (pack.handle) pack.handle.Unload(true);
        loaded.Remove(name);
        Record("unload", !AssetBundle.GetAllLoadedAssetBundles().Any(b => Equal(b.name, name)), "", name);
    }
    IEnumerator Switch(params string[] names)
    {
        yield return ClosePreview();
        var wanted = new HashSet<string>(names);
        for (int i = ordered.Count-1; i >= 0; i--) {
            var item = ordered[i];
            if (wanted.Contains(item.name)) wanted.UnionWith(item.dependencies);
            else Drop(item.name);
        }
        foreach (var b in ordered) if (wanted.Contains(b.name) && !loaded.ContainsKey(b.name)) yield return Load(b);
        if (names.Length == 0) {
            yield return null;
            yield return Resources.UnloadUnusedAssets();
        }
        var actual = new HashSet<string>(AssetBundle.GetAllLoadedAssetBundles().Select(b => b.name), StringComparer.OrdinalIgnoreCase);
        bool matches = actual.SetEquals(wanted);
        status = matches ? $"已加载 {loaded.Count} / {All.Length} 组资源" : "实际驻留组与预期不同";
        Record("snapshot", matches, String.Join(",", wanted.OrderBy(n => n)));
        if (!matches) throw new InvalidDataException(status);
    }
    IEnumerator Repeat(int rounds)
    {
        yield return Switch();
        for (cycle = 1; cycle <= rounds; cycle++) {
            yield return Switch(All);
            yield return null;
            yield return Switch();
        }
        status = rounds + " 轮加载与释放完成，详见报告。";
    }
    IEnumerator Route()
    {
        if (page == 2) yield break;
        if (page == 1) yield return Switch("config", "audio", "equipment");
        else if (state.enemy > 0) yield return Switch("config", "audio", "maps", "characters");
        else yield return Switch("config", "audio", "maps");
    }

    T First<T>(string bundle, int index = 0) where T : UObject
    {
        if (!loaded.TryGetValue(bundle, out var p)) return null;
        return p.assets.OfType<T>().ElementAtOrDefault(index);
    }
    void Turn(string text)
    {
        notice = text;
        state.turns++;
        Save();
        var cue = First<AudioClip>("audio", Math.Min(2, state.stage));
        if (cue) sound.PlayOneShot(cue, 0.45f);
    }
    void Attack()
    {
        int roll = UnityEngine.Random.Range(0,6), hit = 5 + state.level * 2 + roll;
        state.energy--;
        state.enemy = Math.Max(0, state.enemy - hit);
        if (state.enemy == 0) {
            int reward = 12 + state.stage * 6;
            state.gold += reward;
            state.shards++;
            Turn("战利品   +" + reward + " 金币   /   +1 航标碎片");
            Run(Route());
            return;
        }
        int loss = 8 + state.stage * 2 - roll;
        state.hp -= loss;
        if (state.hp > 0) { Turn("挥刀造成 " + hit + " 伤害。反击损失 " + loss + " 生命。"); return; }
        state.hp = 60; state.energy = 10; state.enemy = 0;
        int fee = Math.Min(8, state.gold); state.gold -= fee;
        Turn("船医救你上岸，支付 " + fee + " 金币。");
        Run(Route());
    }

    static readonly Color Back = new Color32(10,26,35,255), Panel = new Color32(19,46,58,255),
        Jade = new Color32(118,228,203,255), Paper = new Color32(244,239,220,255),
        Sand = new Color32(254,201,112,255), Muted = new Color32(162,190,197,255);
    void Fill(Rect r, Color col)
    {
        GUI.color = col; GUI.DrawTexture(r, Texture2D.whiteTexture); GUI.color = Color.white;
    }
    GUIStyle line;
    void Caption(Rect r, string content, Color color, int size = 26, bool centered = false)
    {
        line.fontSize = size; line.normal.textColor = color;
        line.alignment = centered ? TextAnchor.MiddleCenter : TextAnchor.MiddleLeft;
        GUI.Label(r, content, line);
    }
    bool Button(Rect r, string label, bool enabled = true, bool hot = false)
    {
        enabled &= !busy;
        Fill(r, !enabled ? Back : hot ? Jade : Panel);
        Caption(r, label, !enabled ? Muted : hot ? Back : Paper, 26, true);
        return enabled && GUI.Button(r, GUIContent.none, GUIStyle.none);
    }
    Rect Pair(int row, int col) => new Rect(36+330*col, 806+99*row, 318, 84);
    void DrawFrame()
    {
        Fill(new Rect(0,0,720,1280), Back);
        Caption(new Rect(36,18,444,66), "雾 海 归 航", Paper, 44);
        Caption(new Rect(316,22,158,60), "航次  /  " + state.turns, Sand, 22, true);
        if (previewIndex<0 && Button(new Rect(484,17,200,66),"工具裁判",ready,true)) OpenJury();
        Fill(new Rect(36,94,648,122), Panel);
        Caption(new Rect(56,101,610,48), $"生命  {state.hp}/60       潮息  {state.energy}/10       金币  {state.gold}", Jade);
        Caption(new Rect(56,157,610,48), $"潮刃  Lv.{state.level}         暖潮药  {state.potions}         碎片  {state.shards}", Paper);
        for (int i = 0; i < 3; i++) {
            if (Button(new Rect(36+i*220,236,208,78), i==0 ? "航行" : i==1 ? "船舱" : "资源", ready || i==2, i==page)) {
                page = i; confirmReset = false;
                if (ready) Run(Route());
            }
        }
    }
    void DrawSprite(string bundle, int slot, Rect target)
    {
        if (!loaded.TryGetValue(bundle, out var pack) || pack.instances.Count <= slot) return;
        var sprite = pack.instances[slot].GetComponent<SpriteRenderer>().sprite;
        if (!sprite) return;
        // Bundle sprites are individual images, not packed into an atlas.
        GUI.DrawTexture(target, sprite.texture, ScaleMode.ScaleToFit);
    }
    void DrawGame()
    {
        int i = Math.Min(2, state.stage);
        bool battle = state.enemy > 0;
        var cfg = First<VoyageConfig>("config");
        var map = First<Texture2D>("maps", i);
        if (page == 0 && map) GUI.DrawTexture(new Rect(36,338,648,254), map, ScaleMode.ScaleAndCrop);
        if (page == 1) {
            Fill(new Rect(36,338,648,254), Panel);
            for (int j=0; j<3; j++) DrawSprite("equipment",j,new Rect(62+j*214,382,166,166));
        } else if (battle) DrawSprite("characters",i,new Rect(250,354,220,220));
        string port = cfg && state.stage < 3 ? cfg.ports[i] : Ports[state.stage];
        string title = page==1 ? "船舱   /   物资与补给" : battle ? Monsters[i]+"    ·    生命 "+state.enemy : port;
        Caption(new Rect(36,605,648,63), title, Sand, 35);
        string story = page==1 ? "每升一级，伤害增加 2 点。交战时商店关闭，仍可饮药。" :
            battle ? "挥刀消耗 1 点潮息。敌人会在存活时反击。撤退会重置本场战斗。" : Stories[state.stage];
        Caption(new Rect(36,666,648,115), story, Paper, 28);
        if (state.stage == 3) {
            if (Button(Pair(0,0), confirmReset ? "确认新航程" : "重新出海", true, true)) {
                if (!confirmReset) confirmReset = true;
                else { state = new State(); notice = "雾又起了。"; page = 0; confirmReset = false; Save(); Run(Route()); }
            }
            if (confirmReset && Button(Pair(0,1), "保留结局")) confirmReset = false;
        } else {
            if (page == 1) {
                if (Button(Pair(0,0), "购药  −8 金币", !battle && state.gold>=8)) {
                    state.gold-=8; state.potions++; Turn("已装入一瓶暖潮药。");
                }
                if (Button(Pair(0,1), "强化  −20 金币", !battle && state.gold>=20 && state.level<5)) {
                    state.gold-=20; state.level++; Turn("潮刃已强化。");
                }
            } else if (battle) {
                if (Button(Pair(0,0), "挥刀  −1 潮息", state.energy>0, true)) Attack();
                if (Button(Pair(0,1), "撤回营地")) { state.enemy=0; Turn("你躲进了雾里。"); Run(Route()); }
            } else {
                if (Button(Pair(0,0), "探险  −2 潮息", state.energy>=2 && cfg, true)) {
                    state.enemy=cfg.enemies[i]; state.energy-=2; Turn(Monsters[i]+"拦住航道！"); Run(Route());
                }
                if (Button(Pair(0,1), "扎营恢复", state.energy<10 || state.hp<60)) {
                    state.hp=Math.Min(60,state.hp+15); state.energy=Math.Min(10,state.energy+4); Turn("火光温暖了船舱。");
                }
                if (Button(Pair(1,1), "点亮航标  −2 碎片",state.shards>=2)) {
                    state.shards-=2; state.stage++; Turn("驶向「"+Ports[state.stage]+"」。"); Run(Route());
                }
            }
            if (Button(Pair(1,0), "饮药  +25 生命", state.potions>0 && state.hp<60)) {
                state.hp=Math.Min(60,state.hp+25); state.potions--; Turn("暖潮药恢复生命。");
            }
        }
        Caption(new Rect(36,1010,648,76), notice, Jade);
        Caption(new Rect(36,1092,648,84), "收集两枚碎片，点亮本幕航标。潮息每 5 秒恢复 1 点，倒下后船医收取至多 8 金币。", Muted, 23);
        Caption(new Rect(36,1190,648,70), status, Sand, 22);
    }
    void DrawLab()
    {
        Caption(new Rect(36,338,648,92), status, Sand, 25);
        Caption(new Rect(36,435,648,98), loaded.Count>5 ? $"当前驻留 {loaded.Count} 组 · 详细列表见导出记录" : "当前驻留    " + String.Join("  ", loaded.Keys), Jade, 25);
        if (!ready) {
            if (Button(new Rect(36,550,648,84),"重新读取真值清单")) Run(Boot());
        } else {
            if (Button(new Rect(36,550,318,84),"全量载入", true, true)) Run(Switch(All));
            if (Button(new Rect(366,550,318,84),"卸载并回收")) Run(Switch());
            if (Button(new Rect(36,650,318,84),"缺失样本")) Run(Missing());
            if (Button(new Rect(366,650,318,84),"损坏样本")) Run(Broken());
            if (Button(new Rect(36,750,318,84),"循环 5 轮")) Run(Repeat(5));
            if (Button(new Rect(366,750,318,84),"卸载后重载")) Run(Reload());
        }
        if (Button(new Rect(36,850,648,84),"导出 JSON 记录   /   "+history.Count)) Export();
        Caption(new Rect(36,950,648,118), Application.persistentDataPath+"/"+ReportFile, Muted, 21);
        if (ready && Button(new Rect(36,1080,648,84),"展厅 · 3D / 动画 / 影音 / 港口",true,true)) Run(OpenPreview(0));
    }
    IEnumerator Reload() { yield return Switch(); yield return Switch(All); }
    void OnGUI()
    {
        if (line == null) line = new GUIStyle(GUI.skin.label) { font = font, wordWrap = true, richText = false };
        var safe = Screen.safeArea;
        float scale = Mathf.Min(safe.width/720f,safe.height/1280f);
        if (scale <= 0) return;
        var old = GUI.matrix;
        var offset = new Vector3(safe.x+(safe.width-720*scale)/2,Screen.height-safe.yMax+(safe.height-1280*scale)/2,0);
        Fill(new Rect(0,0,Screen.width,Screen.height),Back);
        GUI.matrix = Matrix4x4.TRS(offset,Quaternion.identity,new Vector3(scale,scale,1));
        if (showJury) DrawJury();
        else {
            DrawFrame();
            if (previewIndex>=0) DrawPreview(); else if (page == 2 || !ready) DrawLab(); else DrawGame();
        }
        GUI.matrix = old;
    }
}
