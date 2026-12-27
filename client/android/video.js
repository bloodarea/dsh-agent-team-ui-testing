    // scrcpy 5.2 Streamer.java: codec id, session dimensions, then timestamped Annex B packets.
    async function ANDROID_playVideo(backend, identity, frame, signal, report) {
      const stop = new AbortController();
      const active = AbortSignal.any([signal, stop.signal]);
      let decoder, timer, config, session = false, count = 0, last = 0;
      const watchdog = () => {
        clearTimeout(timer);
        timer = setTimeout(() => stop.abort(), 6000);
      };
      watchdog();
      try {
        const response = await backend.video({ ...identity, geometryVersion: frame.geometryVersion }, active);
        const origin = Number(response.headers.get('X-Android-Origin-Ms'));
        const reader = response.body.getReader();
        let chunk = new Uint8Array(0);
        async function take(size) {
          const data = new Uint8Array(size);
          for (let i = 0; i < size;) {
            if (!chunk.length) {
              const next = await reader.read();
              if (next.done) throw Error('scrcpy stream ended');
              chunk = next.value;
            }
            const n = Math.min(size - i, chunk.length);
            data.set(chunk.subarray(0, n), i);
            i += n;
            chunk = chunk.subarray(n);
          }
          return data;
        }
        if (new DataView((await take(4)).buffer).getUint32(0) !== 0x68323634) throw Error('Expected H.264');
        decoder = new VideoDecoder({ error: () => stop.abort(), output(image) {
          try {
            const canvas = frame.video.current;
            if (!canvas || active.aborted) return;
            if (image.displayWidth !== frame.width || image.displayHeight !== frame.height) return stop.abort();
            canvas.getContext('2d').drawImage(image, 0, 0);
            watchdog();
            const now = performance.now();
            const age = Math.round(Date.now() - origin - image.timestamp / 1000);
            if (!last || now - last >= 500) {
              report(last ? (count + 1) * 1000 / (now - last) : null, age >= 0 && age < 60000 ? age : null);
              last = now;
              count = 0;
            } else count++;
          } finally { image.close(); }
        } });
        while (!active.aborted) {
          const header = new DataView((await take(12)).buffer);
          const flags = header.getUint32(0), size = header.getUint32(8);
          if (flags & 0x80000000) {
            if (session || header.getUint32(4) !== frame.width || size !== frame.height) throw Error('scrcpy geometry changed');
            session = true;
            continue;
          }
          if (!session || !size || size > 8388608) throw Error('Invalid scrcpy packet');
          let data = await take(size);
          if (flags & 0x40000000) {
            config = data;
            const pos = data.findIndex((v, i) => i >= 3 && (v & 31) === 7 && data[i - 1] === 1 && !data[i - 2] && !data[i - 3]);
            if (pos < 0 || pos + 4 > data.length) throw Error('Missing AVC SPS');
            const codec = 'avc1.' + Array.from(data.slice(pos + 1, pos + 4), v => v.toString(16).padStart(2, '0')).join('');
            decoder.configure({ codec, optimizeForLatency: true });
            continue;
          }
          const key = Boolean(flags & 0x20000000);
          if (key && config) {
            const packet = new Uint8Array(config.length + size);
            packet.set(config);
            packet.set(data, config.length);
            data = packet;
          }
          if (decoder.decodeQueueSize > 8) throw Error('Decoder stalled');
          decoder.decode(new EncodedVideoChunk({ type: key ? 'key' : 'delta', data,
            timestamp: (flags & 0x1fffffff) * 4294967296 + header.getUint32(4) }));
        }
      } finally {
        stop.abort();
        clearTimeout(timer);
        if (decoder && decoder.state !== 'closed') decoder.close();
      }
    }
