using System.Collections;
using System.Linq;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.Video;

public sealed partial class VoyageGame
{
    static readonly string[] Galleries = "characters_3d equipment_3d environment effects scenes video audio_bgm audio_sfx audio_voice ui textures".Split(' ');
    static readonly string[] Titles = "守灯人 装备 岛屿 火花 港口场景 短片 航海乐 战斗音效 航线语音 图标 纹理".Split(' ');
    static readonly string[] Motions = "Idle Walk Attack Hit Death".Split(' ');
    int previewIndex=-1, sample, sampleCount;
    RenderTexture target;
    Camera lens;
    VideoPlayer player;
    GameObject subject, rig;
    string scenePath, description;
    IEnumerator ClosePreview()
    {
        if(previewIndex<0 && !rig && scenePath==null) yield break;
        string closed = previewIndex >= 0 ? Galleries[previewIndex] : "";
        previewIndex=-1;
        if(subject) subject.SetActive(false);
        if(sound){sound.Stop();sound.clip=null;sound.loop=false;}
        if(player){player.Stop();player.targetTexture=null;}
        if(lens) lens.targetTexture=null;
        if(scenePath!=null){
            var scene=SceneManager.GetSceneByPath(scenePath);
            if(scene.isLoaded) yield return SceneManager.UnloadSceneAsync(scene);
            scenePath=null;
        }
        if(rig) Destroy(rig);
        if(target){target.Release();Destroy(target);}
        subject=null; target=null; rig=null; lens=null; player=null;
        PublishLab("preview-close", closed);
        yield return null;
    }
    IEnumerator OpenPreview(int index,int number=0)
    {
        string key=Galleries[index];
        yield return Switch(key);
        var pack=loaded[key];
        rig=new GameObject("Gallery");
        sample=number;sampleCount=1;description=key;
        if(key.StartsWith("audio_")){
            var clips=pack.assets.OfType<AudioClip>().ToArray(); sampleCount=clips.Length;
            sound.clip=clips[sample];sound.loop=key=="audio_bgm";sound.Play();
            description=$"{sound.clip.name}  ·  {sound.clip.channels} ch  ·  {sound.clip.frequency} Hz  ·  {sound.clip.length:F2} s";
        }else if(key=="ui"){
            var icons=pack.assets.OfType<Sprite>().ToArray();sampleCount=icons.Length;description=icons[sample].name;
        }else if(key=="textures"){
            var images=pack.assets.OfType<Texture2D>().ToArray();sampleCount=images.Length;
            var img=images[sample];description=$"{img.name}  ·  {img.width} × {img.height}  ·  {img.format}";
        }else{
            target=new RenderTexture(768,576,24);target.Create();
            if(key=="scenes"){
                scenePath=pack.handle.GetAllScenePaths()[0];
                yield return SceneManager.LoadSceneAsync(scenePath,LoadSceneMode.Additive);
                lens=SceneManager.GetSceneByPath(scenePath).GetRootGameObjects().SelectMany(o=>o.GetComponentsInChildren<Camera>()).First();
                lens.targetTexture=target;
            }else if(key=="video"){
                player=rig.AddComponent<VideoPlayer>();player.playOnAwake=false;player.isLooping=true;
                player.renderMode=VideoRenderMode.RenderTexture;player.targetTexture=target;
                player.errorReceived+=(v,msg)=>{description=msg;Record("video-error",false,msg,key);};
                player.clip=pack.assets.OfType<VideoClip>().First();player.Play();
            }else{
                sampleCount=index==0?Motions.Length:pack.instances.Count;
                subject=pack.instances[index==0?0:sample];subject.SetActive(true);
                subject.transform.rotation=Quaternion.identity;
                if(index==0){var animator=subject.GetComponentInChildren<Animator>();animator.Play(Motions[sample],0,0);description=Motions[sample];}
                else description=subject.name.Replace("(Clone)","");
                var renderers=subject.GetComponentsInChildren<Renderer>();
                var bounds=new Bounds(subject.transform.position,Vector3.one*0.25f);
                foreach(var renderer in renderers) bounds.Encapsulate(renderer.bounds);
                float range=key=="effects"?3f:Mathf.Max(.4f,bounds.extents.magnitude*1.24f);
                if(index==0){bounds.center=subject.transform.position+Vector3.up*1.1f; range=1.55f;}
                lens=rig.AddComponent<Camera>();lens.targetTexture=target;lens.orthographic=true;lens.orthographicSize=range;
                lens.clearFlags=CameraClearFlags.SolidColor;lens.backgroundColor=new Color(.05f,.16f,.21f);
                lens.transform.position=bounds.center+new Vector3(0,.6f,-4f)*range;lens.transform.LookAt(bounds.center);
                var sun=new GameObject("Key").AddComponent<Light>();sun.transform.SetParent(rig.transform);sun.type=LightType.Directional;sun.transform.rotation=Quaternion.Euler(32,25,0);
            }
        }
        previewIndex=index;Record("preview-request",true,description,key);
    }
    void DrawPreview()
    {
        int n=previewIndex;
        Caption(new Rect(36,324,648,80),Titles[n]+"   "+(sample+1)+" / "+sampleCount,Sand,34);
        var box=new Rect(36,408,648,486);
        if(target) GUI.DrawTexture(box,target,ScaleMode.ScaleToFit);
        else if(Galleries[n]=="ui") DrawSpriteIcon(loaded["ui"].assets.OfType<Sprite>().ElementAt(sample));
        else if(Galleries[n]=="textures") GUI.DrawTexture(box,loaded[Galleries[n]].assets.OfType<Texture2D>().ElementAt(sample),ScaleMode.ScaleToFit);
        else if(sound.clip){Caption(box,sound.time.ToString("F1")+"  /  "+sound.clip.length.ToString("F1")+" s",Paper,44);Fill(new Rect(36,820,648*sound.time/Mathf.Max(.01f,sound.clip.length),8),Jade);}
        Caption(new Rect(36,900,648,90),description,Paper,22);
        if(Button(new Rect(36,1000,202,82),"上一类")) Run(OpenPreview((n+Galleries.Length-1)%Galleries.Length));
        if(Button(new Rect(259,1000,202,82),sampleCount>1?"切换样本":"重新播放",true,true)) Run(OpenPreview(n,(sample+1)%sampleCount));
        if(Button(new Rect(482,1000,202,82),"下一类")) Run(OpenPreview((n+1)%Galleries.Length));
        if(Button(new Rect(36,1100,648,82),"退出展厅并卸载")) Run(Switch());
    }
    void DrawSpriteIcon(Sprite icon)
    {
        var r=icon.textureRect; var t=icon.texture;
        GUI.DrawTextureWithTexCoords(new Rect(168,459,384,384),t,new Rect(r.x/t.width,r.y/t.height,r.width/t.width,r.height/t.height));
    }
}
