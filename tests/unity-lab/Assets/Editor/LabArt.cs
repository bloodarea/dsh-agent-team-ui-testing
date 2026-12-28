using System;
using System.IO;
using UnityEditor;
using UnityEngine;

// All art is generated in project space; no external samples or packages.
internal static class LabArt
{
    private static Color32 RGB(int hex) => new Color32((byte)(hex >> 16), (byte)(hex >> 8), (byte)hex, 255);

    private static readonly Color32[] Sky = {RGB(0x407580), RGB(0x774c65), RGB(0x161d40)};
    private static readonly Color32[] Glow = {RGB(0xf4dca8), RGB(0xffac74), RGB(0x658baa)};
    private static readonly Color32[] Ink = {RGB(0x153944), RGB(0x321e3c), RGB(0x0d1429)};

    private static Color32 Landscape(int chapter, int x, int y)
    {
        int cx = 102 + chapter * 139;
        const int horizon = 66;
        Color32 light = RGB(0xffedaf);
        if (y < horizon)
        {
            int ripple = (int)(6 * Math.Sin(y * 0.88) + 12 * Math.Cos(y * 0.45));
            if (Math.Abs(x - cx + ripple) < 6 + y / 4 && y % 4 == 1) return light;
            return Color32.Lerp(Ink[chapter], Sky[chapter], (y + (x / 13 + y * 17) % 9) / 82f);
        }
        // A harbour, a broken reef, and a lighthouse city share one horizon.
        int distance = Math.Abs(x - (chapter == 0 ? 367 : chapter == 1 ? 156 : 102));
        int height = y - horizon;
        int towerTop = chapter == 2 ? 116 : 71;
        if (chapter != 1 && height < towerTop && distance < 6 + (towerTop - height) / 9)
            return height > towerTop - 16 && height < towerTop - 6 ? light : Ink[chapter];
        if (chapter == 1 && distance < 54 && height < 97 - distance * 2 && distance > 5)
            return (height + distance) % 19 == 0 ? Glow[1] : Ink[1];
        if (chapter == 2 && distance < 120 && height < 12 + (x / 19 * 17) % 41)
            return x % 11 < 2 && y % 12 < 4 ? light : Ink[2];
        if (height < 10 + 7 * Math.Sin(x * 0.08) + 11 * Math.Cos(x * 0.044)) return Ink[chapter];
        if (height < 24 + 10 * Math.Sin(x * 0.021 + chapter) + 12 * Math.Cos(x * 0.061)) return Sky[chapter];
        if ((x - cx) * (x - cx) + (y - 159) * (y - 159) < 31 * 31) return light;
        return Color32.Lerp(Glow[chapter], Sky[chapter], height / 174f);
    }

    private static Color32 Emblem(string group, int chapter, int px, int py)
    {
        int x = px / 3 - 16, y = py / 3 - 16, d = Math.Abs(x);
        Color32 pearl = RGB(0xffecb4), copper = RGB(0xff895c), jade = RGB(0x64e2bb);
        if (group == "characters")
        {
            bool body = chapter == 0 ? d * d + y * y * 2 < 86 :
                chapter == 1 ? d < 9 - Math.Abs(y) / 2 && y < 12 : d < 8 && Math.Abs(y) < 11;
            if (body)
            {
                if (d >= 2 && d <= 5 && y >= 1 && y <= 3) return pearl;
                if (d < 3 && y < -2 && y > -5) return Ink[0];
                return y + d > 6 ? Glow[chapter] : chapter == 0 ? copper : chapter == 1 ? jade : RGB(0x9088e5);
            }
            if (chapter == 0 && (Math.Abs(d - 11) + Math.Abs(y - 4) < 5 || (y < 0 && d - y == 12))) return copper;
            if (chapter == 1 && d <= 12 && Math.Abs(y) + d < 17 && d + y > 1) return Sky[0];
            if (chapter == 2 && d < 13 && d >= 8 && y < 5 && y > -9) return RGB(0x685aa1);
        }
        else if (group == "equipment")
        {
            if (chapter == 0 && Math.Abs(x - y) < 4 && x + y < 24 && x + y > -12) return x > y ? jade : pearl;
            if (chapter == 0 && ((Math.Abs(x + y + 11) <= 2 && Math.Abs(x - y) < 12) || (x < -5 && Math.Abs(x - y) < 3 && x > -13))) return copper;
            if (chapter == 1 && (x*x + (y+3)*(y+3) < 80 || d < 4 && y > 0 && y < 12)) return y > 8 ? copper : y >= 1 ? pearl : jade;
            if (chapter == 2 && d * 2 + Math.Abs(y) < 15) return x < 0 ? pearl : jade;
        }
        else if (d + Math.Abs(y) < 14 && (d < 2 || Math.Abs(y) < 2 || d + Math.Abs(y) > 11)) return pearl;
        return new Color32(0, 0, 0, 0);
    }

    internal static void Image(string path, string group, int chapter, bool sprite)
    {
        bool map = group == "maps";
        int w = map ? 512 : 96, h = map ? 240 : 96;
        var texture = new Texture2D(w, h, TextureFormat.RGBA32, false);
        try
        {
            var pixels = new Color32[w * h];
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++)
                    pixels[y * w + x] = map ? Landscape(chapter, x, y) : Emblem(group, chapter, x, y);
            texture.SetPixels32(pixels);
            texture.Apply();
            File.WriteAllBytes(path, texture.EncodeToPNG());
        }
        finally { UnityEngine.Object.DestroyImmediate(texture); }
        AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
        var importer = (TextureImporter)AssetImporter.GetAtPath(path);
        importer.textureType = sprite ? TextureImporterType.Sprite : TextureImporterType.Default;
        if (sprite) importer.spriteImportMode = SpriteImportMode.Single;
        importer.npotScale = TextureImporterNPOTScale.None;
        importer.alphaIsTransparency = true;
        importer.mipmapEnabled = false;
        importer.filterMode = FilterMode.Point;
        importer.textureCompression = TextureImporterCompression.Uncompressed;
        importer.SaveAndReimport();
    }

    internal static void Chime(string path, int chapter)
    {
        const int frequency = 22050, count = frequency;
        double pitch = new[] { 329.63, 440.0, 493.88 }[chapter];
        using (var writer = new BinaryWriter(File.Create(path)))
        {
            writer.Write(0x46464952); writer.Write(36 + count * 2); writer.Write(0x45564157);
            writer.Write(0x20746d66); writer.Write(16); writer.Write((short)1); writer.Write((short)1);
            writer.Write(frequency); writer.Write(2 * frequency); writer.Write((short)2); writer.Write((short)16);
            writer.Write(0x61746164); writer.Write(2 * count);
            for (int i = 0; i < count; ++i)
            {
                double time = i / (double)frequency, phase = time * Math.PI * 2 * pitch;
                double env = Math.Min(time * 75, 1) * Math.Exp(-6.5 * time);
                writer.Write((short)(16000 * env * (Math.Sin(phase) + 0.31 * Math.Sin(phase * 1.5))));
            }
        }
        AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
    }
}
