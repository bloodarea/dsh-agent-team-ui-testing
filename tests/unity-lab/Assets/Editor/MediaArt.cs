using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.U2D;
using UnityEngine;
using UnityEngine.U2D;

public static class MediaArt
{
    const string Source = "Assets/SourceMedia/";
    const ImportAssetOptions Sync = ImportAssetOptions.ForceSynchronousImport;

    static string Import(string path, string text = null)
    {
        if (text == null) File.Copy(Source + Path.GetFileName(path), path, true);
        else File.WriteAllText(path, text);
        AssetDatabase.ImportAsset(path, Sync);
        if (!AssetDatabase.LoadMainAssetAtPath(path)) throw new IOException("Could not import " + path);
        return path;
    }

    public static Dictionary<string, string[]> Generate(string root)
    {
        foreach (var group in new[] { "ui", "fonts", "video", "data" })
            Directory.CreateDirectory(root + "/" + group);
        AssetDatabase.Refresh(Sync);
        EditorSettings.spritePackerMode = SpritePackerMode.AlwaysOnAtlas;
        var paths = new List<string>();
        var sprites = new List<Sprite>();
        foreach (var name in new[] { "helm", "chart", "beacon" })
        {
            string path = Import(root + "/ui/" + name + ".png");
            var importer = (TextureImporter)AssetImporter.GetAtPath(path);
            importer.textureType = TextureImporterType.Sprite;
            importer.spriteImportMode = SpriteImportMode.Single;
            importer.mipmapEnabled = false;
            importer.alphaIsTransparency = true;
            importer.textureCompression = TextureImporterCompression.Uncompressed;
            importer.SaveAndReimport();
            var sprite = AssetDatabase.LoadAssetAtPath<Sprite>(path);
            if (!sprite) throw new IOException("Unable to import sprite " + path);
            sprites.Add(sprite);
            paths.Add(path);
        }
        string atlasPath = root + "/ui/voyage.spriteatlas";
        var atlas = AssetDatabase.LoadAssetAtPath<SpriteAtlas>(atlasPath);
        if (!atlas)
        {
            atlas = new SpriteAtlas();
            AssetDatabase.CreateAsset(atlas, atlasPath);
        }
        else atlas.Remove(atlas.GetPackables());
        var settings = atlas.GetPackingSettings();
        settings.enableRotation = false;
        settings.enableTightPacking = false;
        atlas.SetPackingSettings(settings);
        foreach (string platform in new[]{"DefaultTexturePlatform", "Android", "Standalone"}) {
            var format = atlas.GetPlatformSettings(platform);
            format.name=platform;
            format.overridden=platform!="DefaultTexturePlatform";
            format.maxTextureSize=1024;
            format.textureCompression=TextureImporterCompression.Uncompressed;
            format.format=TextureImporterFormat.RGBA32;
            atlas.SetPlatformSettings(format);
        }
        atlas.SetIncludeInBuild(true);
        atlas.Add(sprites.ToArray());
        EditorUtility.SetDirty(atlas);
        AssetDatabase.SaveAssets();
        SpriteAtlasUtility.PackAtlases(new[] { atlas }, EditorUserBuildSettings.activeBuildTarget, false);
        if (atlas.spriteCount != sprites.Count) throw new InvalidDataException("Unexpected atlas sprite count");
        paths.Add(atlasPath);
        return new Dictionary<string, string[]>
        {
            { "ui", paths.ToArray() },
            // Lora from https://github.com/google/fonts/tree/main/ofl/lora, licensed under SIL OFL 1.1.
            { "fonts", new[] { Import(root + "/fonts/Lora.ttf"), Import(root + "/fonts/OFL.txt") } },
            { "video", new[] { Import(root + "/video/harbor.mp4") } },
            { "data", new[] {
                Import(root + "/data/route.json", "{\"version\":1,\"ports\":[\"沉钟渡\",\"盐骨礁\",\"无灯城\"],\"icons\":[\"helm\",\"chart\",\"beacon\"]}"),
                Import(root + "/data/signal.txt", "FOG VOYAGE\n潮汐信号｜西南风，落潮。\n看见第三道灯光后向北转舵。\n") } }
        };
    }
}
