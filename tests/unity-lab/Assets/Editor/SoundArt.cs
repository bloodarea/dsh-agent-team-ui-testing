using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

public static class SoundArt
{
    const double Tau = 2 * Math.PI;
    const int MusicRate = 44100;

    public static Dictionary<string, string[]> Generate(string root)
    {
        string music = root + "/audio_bgm/", effects = root + "/audio_sfx/", voice = root + "/audio_voice/";
        foreach (string folder in new[] { music, effects, voice }) Directory.CreateDirectory(folder);
        var paths = new Dictionary<string, string[]> {
            { "audio_bgm", new[] { music + "tide.wav" } },
            { "audio_sfx", new[] { effects + "surf.wav", effects + "slash.wav", effects + "footstep.wav", effects + "pickup.wav" } },
            { "audio_voice", new[] { voice + "harbor.wav", voice + "reef.wav", voice + "city.wav" } }
        };
        WriteWave(paths["audio_bgm"][0], MusicRate, 2, Tide());
        foreach (var path in paths["audio_voice"])
            File.Copy("Assets/SourceAudio/" + Path.GetFileName(path), path, true);
        for (int i = 0; i < 4; i++)
            WriteWave(paths["audio_sfx"][i], 24000, i == 0 ? 2 : 1, Effect(i));

        AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);
        foreach (var group in paths)
        foreach (string path in group.Value)
        {
            var importer = AssetImporter.GetAtPath(path) as AudioImporter;
            if (importer == null) throw new IOException("Missing audio importer: " + path);
            importer.forceToMono = false;
            var settings = importer.defaultSampleSettings;
            settings.sampleRateSetting = AudioSampleRateSetting.PreserveSampleRate;
            settings.compressionFormat = group.Key != "audio_sfx" ? AudioCompressionFormat.Vorbis :
                path.EndsWith("pickup.wav", StringComparison.Ordinal) ? AudioCompressionFormat.PCM : AudioCompressionFormat.ADPCM;
            settings.loadType = group.Key == "audio_bgm" ? AudioClipLoadType.CompressedInMemory : AudioClipLoadType.DecompressOnLoad;
            settings.quality = .78f;
            importer.defaultSampleSettings = settings;
            importer.SetOverrideSampleSettings("Android", settings);
            importer.SaveAndReimport();
            var clip = AssetDatabase.LoadAssetAtPath<AudioClip>(path);
            if (!clip || clip.samples == 0 || importer.GetOverrideSampleSettings("Android").compressionFormat != settings.compressionFormat)
                throw new IOException("Unexpected audio import: " + path);
        }
        return paths;
    }

    // 16 bars in 4/4 at 120 BPM. Wrap release tails across the loop seam.
    static float[] Tide()
    {
        var mix = new float[MusicRate * 32 * 2];
        int[,] chords = { { 38, 57, 62, 65 }, { 34, 53, 58, 62 }, { 41, 57, 60, 65 }, { 36, 55, 60, 64 },
                         { 43, 58, 62, 65 }, { 38, 57, 62, 65 }, { 34, 53, 58, 62 }, { 33, 52, 57, 64 } };
        int[,] melody = { { 69, 72, 74 }, { 77, 74, 72 }, { 69, 67, 65 }, { 67, 64, 60 },
                         { 62, 65, 70 }, { 69, 65, 62 }, { 65, 69, 74 }, { 76, 72, 69 } };
        for (int bar = 0; bar < 16; bar++)
        {
            int row = bar % 8;
            Note(mix, bar * 2, chords[row, 0], 0, .45, true);
            for (int k = 0; k < 3; k++)
            {
                Note(mix, bar * 2, chords[row, k + 1], (k - 1) * .55, .14, true);
                Note(mix, bar * 2 + k * .75, melody[row, k], .18, .34, false);
                Note(mix, bar * 2 + k * .75 + .375, melody[row, k], -.52, .065, false);
                if (bar >= 8) Note(mix, bar * 2 + .25 + k * .5, chords[row, k + 1] + 12, .6, .10, false);
            }
        }
        return mix;
    }

    static void Note(float[] mix, double start, int midi, double pan, double gain, bool pad)
    {
        int offset = (int)(start * MusicRate);
        double hz = 440 * Math.Pow(2, (midi - 69) / 12.0);
        for (int i = 0; i < MusicRate * (pad ? 3 : 2); i++)
        {
            double t = i / (double)MusicRate, phase = Tau * hz * t;
            double sound = pad
                ? (Math.Sin(phase) + .35 * Math.Sin(phase * 1.003)) * Math.Pow(Math.Sin(Math.PI * t / 3), 2)
                : (Math.Sin(phase) + .3 * Math.Sin(phase * 2.01)) * Math.Min(1, t * 150) * Math.Exp(-4.5 * t);
            int pos = (offset + i) * 2 % mix.Length;
            mix[pos] += (float)(gain * sound * (1 - pan));
            mix[pos + 1] += (float)(gain * sound * (1 + pan));
        }
    }

    static float[] Effect(int kind)
    {
        int channels = kind == 0 ? 2 : 1;
        int frames = new[] { 192000, 12000, 7200, 24000 }[kind];
        var mix = new float[frames * channels];
        var random = new System.Random(827 + kind);
        for (int ch = 0; ch < channels; ch++)
        {
            double low = 0, high = 0;
            for (int i = 0; i < frames; i++)
            {
                double t = i / 24000.0, noise = random.NextDouble() * 2 - 1;
                low += .037 * (noise - low);
                high += .56 * (noise - high);
                double value;
                if (kind == 0) // Rolling surf with a stereo delay between crests.
                    value = (low + .19 * high) * (.60 - .37 * Math.Cos(Tau * (t - .22 * ch) / 4));
                else if (kind == 1)
                    value = (.7 * high + .3 * Math.Sin(Tau * (1100 - 900 * t) * t)) * Math.Exp(-135 * (t - .15) * (t - .15));
                else if (kind == 2)
                    value = (Math.Sin(Tau * 95 * t) + 2 * low) * Math.Exp(-24 * t) + .40 * high * Math.Exp(-40 * Math.Abs(t - .095));
                else
                    value = Math.Sin(Tau * 880 * t) * Math.Exp(-7 * t) + (t < .125 ? 0 : Math.Sin(Tau * 1320 * (t - .125)) * Math.Exp(-6 * (t - .125)));
                double fade = Math.Min(1, Math.Min(i, frames - i - 1) / 96.0);
                mix[i * channels + ch] = (float)(value * fade);
            }
        }
        return mix;
    }

    static void WriteWave(string path, int rate, int channels, float[] samples)
    {
        float peak = 0;
        foreach (var sample in samples) peak = Math.Max(peak, Math.Abs(sample));
        if (peak < .001f) throw new InvalidDataException(path);
        using (var w = new BinaryWriter(File.Create(path)))
        {
            w.Write(0x46464952); w.Write(36 + 2 * samples.Length); w.Write(0x45564157);
            w.Write(0x20746D66); w.Write(16); w.Write((short)1); w.Write((short)channels);
            w.Write(rate); w.Write(rate * 2 * channels); w.Write((short)(2 * channels)); w.Write((short)16);
            w.Write(0x61746164); w.Write(2 * samples.Length);
            foreach (var sample in samples) w.Write((short)Math.Round(sample * 24900 / peak));
        }
    }
}
