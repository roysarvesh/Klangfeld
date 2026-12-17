(function (root) {
  'use strict';

  const DEFAULT_COLORS = {
    recording: '#ff2e93',
    preprocessing: '#fbbd23',
    audio_creation: '#36d399',
    grid: 'rgba(244, 246, 251, 0.08)',
    glow: 'rgba(255, 46, 147, 0.28)'
  };

  class AudioMotionEngine {
    constructor(canvas, colors) {
      this.canvas = canvas;
      this.colors = Object.assign({}, DEFAULT_COLORS, colors || {});
      this.stage = 'Idle';
      this.rms = 0.02;
      this.bars = new Array(32).fill(0.05);
      this.peaks = new Array(32).fill(0.05);
      this.prepMeta = { noise_floor: 0.005, rms_peak: 0.2, speech_secs: 0.5 };
      this.createMeta = { progress: 0.0, amplitude: 0.25, kind: 'chime' };
      this._raf = 0;
      this._phase = 0;
      this._reducedMotion =
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      this.drawFrame();
    }

    setTheme(motionColors) {
      this.colors = Object.assign({}, DEFAULT_COLORS, motionColors || {});
      this.drawFrame();
    }

    setStage(stage, payload) {
      const prev = this.stage;
      this.stage = stage || 'Idle';
      if (payload) {
        if (typeof payload.rms === 'number') {
          this.rms = Math.max(0.01, Math.min(1.0, payload.rms * 4.5));
          for (let i = 0; i < this.bars.length; i++) {
            const shape = 0.55 + 0.45 * Math.sin(i * 0.42 + this._phase * 2.2);
            const target = Math.min(1.0, Math.max(0.06, this.rms * shape));
            this.bars[i] = this.bars[i] * 0.45 + target * 0.55;
            this.peaks[i] = Math.max(this.peaks[i] * 0.96, this.bars[i]);
          }
        }
        if (this.stage === 'Preprocessing' && typeof payload.rms_peak === 'number') {
          this.prepMeta = Object.assign({}, this.prepMeta, payload);
        }
        if (this.stage === 'AudioCreation' && typeof payload.amplitude === 'number') {
          this.createMeta = Object.assign({}, this.createMeta, payload);
        }
      }

      const active =
        this.stage === 'Recording' ||
        this.stage === 'Preprocessing' ||
        this.stage === 'Transcribing' ||
        this.stage === 'Cleaning' ||
        this.stage === 'AudioCreation';

      if (!active || this._reducedMotion) {
        if (this._raf) {
          cancelAnimationFrame(this._raf);
          this._raf = 0;
        }
        this.drawFrame();
      } else if (prev !== this.stage || !this._raf) {
        this._loop();
      }
    }

    _loop() {
      if (this._raf) cancelAnimationFrame(this._raf);
      const tick = () => {
        this._phase += 0.08;
        if (this.stage === 'Recording') {
          for (let i = 0; i < this.bars.length; i++) {
            const ripple = 0.06 + 0.04 * Math.abs(Math.sin(this._phase + i * 0.35));
            const target = Math.max(ripple, this.rms * (0.5 + 0.5 * Math.sin(this._phase * 1.7 + i * 0.4)));
            this.bars[i] = this.bars[i] * 0.72 + target * 0.28;
            this.peaks[i] = Math.max(this.peaks[i] * 0.975, this.bars[i]);
          }
        }
        this.drawFrame();
        if (
          this.stage === 'Recording' ||
          this.stage === 'Preprocessing' ||
          this.stage === 'Transcribing' ||
          this.stage === 'Cleaning' ||
          this.stage === 'AudioCreation'
        ) {
          this._raf = requestAnimationFrame(tick);
        } else {
          this._raf = 0;
        }
      };
      this._raf = requestAnimationFrame(tick);
    }

    drawFrame() {
      const cv = this.canvas;
      if (!cv) return;
      const g = cv.getContext('2d');
      if (!g) return;
      const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
      const w = cv.clientWidth || 520;
      const h = cv.clientHeight || 78;
      if (cv.width !== Math.floor(w * dpr) || cv.height !== Math.floor(h * dpr)) {
        cv.width = Math.floor(w * dpr);
        cv.height = Math.floor(h * dpr);
      }
      g.save();
      g.scale(dpr, dpr);
      g.clearRect(0, 0, w, h);

      // Subtle studio centerline grid
      g.strokeStyle = this.colors.grid;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(0, h / 2);
      g.lineTo(w, h / 2);
      g.stroke();

      if (this.stage === 'Recording') {
        this._drawRecording(g, w, h);
      } else if (this.stage === 'Preprocessing' || this.stage === 'Transcribing' || this.stage === 'Cleaning') {
        this._drawPreprocessing(g, w, h);
      } else if (this.stage === 'AudioCreation') {
        this._drawAudioCreation(g, w, h);
      } else {
        this._drawIdle(g, w, h);
      }
      g.restore();
    }

    _drawIdle(g, w, h) {
      g.strokeStyle = this.colors.grid;
      g.lineWidth = 2;
      g.beginPath();
      g.moveTo(8, h / 2);
      g.lineTo(w - 8, h / 2);
      g.stroke();
    }

    _drawRecording(g, w, h) {
      const count = this.bars.length;
      const slot = w / count;
      const barW = Math.max(3, slot * 0.54);
      g.fillStyle = this.colors.recording;
      for (let i = 0; i < count; i++) {
        const amp = Math.min(1, Math.max(0.06, this.bars[i]));
        const bh = Math.max(5, amp * (h - 14));
        const x = i * slot + (slot - barW) / 2;
        const y = (h - bh) / 2;
        g.fillRect(x, y, barW, bh);

        // Peak hold marker
        const py = Math.max(3, h / 2 - this.peaks[i] * ((h - 14) / 2) - 3);
        g.fillRect(x, py, barW, 2);
      }
    }

    _drawPreprocessing(g, w, h) {
      const mid = h / 2;
      const sweepX = this._reducedMotion ? w * 0.55 : ((this._phase * 55) % (w + 90)) - 45;

      // Raw noisy trace (faded)
      g.strokeStyle = this.colors.grid;
      g.lineWidth = 1.5;
      g.beginPath();
      for (let x = 0; x <= w; x += 6) {
        const jitter = Math.sin(x * 0.25 + this._phase * 3) * 11 + Math.cos(x * 0.6) * 5;
        const y = mid + jitter;
        if (x === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();

      // Conditioned smooth VAD-cleaned curve
      g.strokeStyle = this.colors.preprocessing;
      g.lineWidth = 2.6;
      g.beginPath();
      for (let x = 0; x <= w; x += 4) {
        const gate = x < sweepX ? 1.0 : 0.35;
        const y = mid + Math.sin(x * 0.045 - this._phase * 1.4) * (16 * gate);
        if (x === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();

      // Conditioning sweep gate bar
      g.fillStyle = this.colors.glow;
      g.fillRect(Math.max(0, sweepX - 14), 6, 28, h - 12);
    }

    _drawAudioCreation(g, w, h) {
      const mid = h / 2;
      const amp = Math.max(0.2, this.createMeta.amplitude || 0.55);

      // Primary harmonic synthesis wave + mirrored shimmer ribbon
      for (let layer = 0; layer < 2; layer++) {
        g.strokeStyle = layer === 0 ? this.colors.audio_creation : this.colors.glow;
        g.lineWidth = layer === 0 ? 2.8 : 5.0;
        g.beginPath();
        for (let x = 0; x <= w; x += 4) {
          const env = Math.sin((x / w) * Math.PI);
          const freq = layer === 0 ? 0.055 : 0.032;
          const phaseShift = layer === 0 ? this._phase * 2.1 : -this._phase * 1.3;
          const y = mid + Math.sin(x * freq + phaseShift) * (amp * (h * 0.42) * env);
          if (x === 0) g.moveTo(x, y);
          else g.lineTo(x, y);
        }
        g.stroke();
      }

      // Synthesis progress bar along bottom edge
      const prog = Math.max(0.08, Math.min(1.0, this.createMeta.progress || 0.45));
      g.fillStyle = this.colors.audio_creation;
      g.fillRect(0, h - 3, w * prog, 3);
    }

    destroy() {
      if (this._raf) {
        cancelAnimationFrame(this._raf);
        this._raf = 0;
      }
    }
  }

  root.AudioMotionEngine = AudioMotionEngine;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = AudioMotionEngine;
  }
})(typeof window !== 'undefined' ? window : globalThis);
