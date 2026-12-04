import { describe, it, expect } from 'vitest';
import {
  StreamingAudioResampler,
  SUPPORTED_SAMPLE_RATES,
  CHEBY2_44K_SOS,
  CHEBY2_48K_SOS,
  CHEBY2_96K_SOS,
  getWakeWordWorkletCode,
  WAKE_WORD_WORKLET_NAME,
} from '../audio/wakeWordWorklet';

/** Evaluate magnitude response |H(e^{jw})| in dB for a cascade of SOS biquads. */
function evaluateSosMagnitudeDb(sos: number[][], fs: number, freqHz: number): number {
  const w = (2 * Math.PI * freqHz) / fs;
  const cosW = Math.cos(w);
  const sinW = Math.sin(w);
  const cos2W = Math.cos(2 * w);
  const sin2W = Math.sin(2 * w);

  let magSq = 1.0;
  for (const [b0, b1, b2, a0, a1, a2] of sos) {
    const numRe = b0 + b1 * cosW + b2 * cos2W;
    const numIm = -b1 * sinW - b2 * sin2W;
    const denRe = a0 + a1 * cosW + a2 * cos2W;
    const denIm = -a1 * sinW - a2 * sin2W;
    magSq *= (numRe * numRe + numIm * numIm) / (denRe * denRe + denIm * denIm);
  }
  return 10 * Math.log10(Math.max(magSq, 1e-30));
}

/** Compute maximum pole radius of a cascade of SOS biquads. */
function maxPoleRadius(sos: number[][]): number {
  let maxR = 0.0;
  for (const [, , , a0, a1, a2] of sos) {
    const disc = a1 * a1 - 4 * a0 * a2;
    if (disc >= 0) {
      const r1 = Math.abs((-a1 + Math.sqrt(disc)) / (2 * a0));
      const r2 = Math.abs((-a1 - Math.sqrt(disc)) / (2 * a0));
      maxR = Math.max(maxR, r1, r2);
    } else {
      // Complex conjugate pair magnitude squared = a2 / a0
      const r = Math.sqrt(Math.abs(a2 / a0));
      maxR = Math.max(maxR, r);
    }
  }
  return maxR;
}

describe('Filter Coefficients Verification (Chebyshev Type II N=6, rs=24 dB, fs_stop=8 kHz)', () => {
  const rateTable: Array<[number, number[][]]> = [
    [44100, CHEBY2_44K_SOS],
    [48000, CHEBY2_48K_SOS],
    [96000, CHEBY2_96K_SOS],
  ];

  it.each(rateTable)('verifies pole stability (< 1.0) at %i Hz', (_fs, sos) => {
    const poleMax = maxPoleRadius(sos);
    expect(poleMax).toBeGreaterThan(0);
    expect(poleMax).toBeLessThan(0.95);
  });

  it.each(rateTable)(
    'verifies flat passband (<= 0.01 dB loss up to 4 kHz) and >= 24 dB stopband attenuation >= 8 kHz at %i Hz',
    (fs, sos) => {
      // Passband flatness
      expect(evaluateSosMagnitudeDb(sos, fs, 100)).toBeGreaterThan(-0.001);
      expect(evaluateSosMagnitudeDb(sos, fs, 1000)).toBeGreaterThan(-0.001);
      expect(evaluateSosMagnitudeDb(sos, fs, 4000)).toBeGreaterThan(-0.002);

      // Transition band
      const db6k = evaluateSosMagnitudeDb(sos, fs, 6000);
      expect(db6k).toBeGreaterThan(-0.5);

      // Stopband edge (8,000 Hz) must be ~ -24.0 dB
      const db8k = evaluateSosMagnitudeDb(sos, fs, 8000);
      expect(db8k).toBeLessThanOrEqual(-23.99);
      expect(db8k).toBeGreaterThanOrEqual(-24.01);

      // Stopband region above 8,000 Hz must maintain >= 24 dB attenuation
      for (const f of [9000, 12000, 16000, fs / 2 - 1]) {
        expect(evaluateSosMagnitudeDb(sos, fs, f)).toBeLessThanOrEqual(-23.99);
      }
    }
  );
});

describe('AudioWorklet Code & StreamingAudioResampler Verification', () => {
  it('registers only 44100, 48000, and 96000 Hz and rejects unsupported rates', () => {
    expect(Object.keys(SUPPORTED_SAMPLE_RATES).map(Number)).toEqual([44100, 48000, 96000]);

    for (const badRate of [8000, 16000, 22050, 32000, 88200, 192000]) {
      expect(() => new StreamingAudioResampler(badRate)).toThrow(
        `Unsupported sample rate: ${badRate} Hz`
      );
    }
  });

  it('generates self-contained AudioWorklet code with stereo-to-mono, NaN guard, and SOS tables', () => {
    const code = getWakeWordWorkletCode();
    expect(code).toContain('class WakeWordIngestionProcessor extends AudioWorkletProcessor');
    expect(code).toContain(`registerProcessor('${WAKE_WORD_WORKLET_NAME}', WakeWordIngestionProcessor)`);
    expect(code).toContain('UNSUPPORTED_SAMPLE_RATE');
    expect(code).toContain('Number.isFinite');
    expect(code).toContain('sum / numChannels');
  });

  it('converts stereo input to mono accurately by averaging channels', () => {
    const resampler = new StreamingAudioResampler(48000);
    const outSamples: number[] = [];
    resampler.onFrame = (pcm) => {
      for (let i = 0; i < pcm.length; i++) outSamples.push(pcm[i]);
    };

    // Equal and opposite phase stereo channels -> exact cancellation to 0
    for (let q = 0; q < 30; q++) {
      const left = new Float32Array(128).fill(0.5);
      const right = new Float32Array(128).fill(-0.5);
      resampler.processQuantum([left, right]);
    }
    expect(outSamples.length).toBe(1280);
    for (const s of outSamples) {
      expect(s).toBe(0);
    }

    // Asymmetric stereo channels (0.8, 0.2) -> mono mean = 0.5
    resampler.reset();
    outSamples.length = 0;
    for (let q = 0; q < 30; q++) {
      const left = new Float32Array(128).fill(0.8);
      const right = new Float32Array(128).fill(0.2);
      resampler.processQuantum([left, right]);
    }
    expect(outSamples.length).toBe(1280);
    // After filter settle, DC 0.5 -> Math.round(0.5 * 32767) = 16384
    expect(outSamples[1279]).toBe(16384);
  });

  it('maintains constant DC input accuracy across all 3 sample rates without boundary glitches', () => {
    for (const fs of [44100, 48000, 96000]) {
      const resampler = new StreamingAudioResampler(fs);
      const collected: number[] = [];
      resampler.onFrame = (pcm) => {
        for (let i = 0; i < pcm.length; i++) collected.push(pcm[i]);
      };

      const quantaNeeded = Math.ceil((1280 * (fs / 16000)) / 128) + 2;
      for (let q = 0; q < quantaNeeded; q++) {
        resampler.processQuantum(new Float32Array(128).fill(0.25));
      }

      expect(collected.length).toBe(1280);
      const expectedInt16 = Math.round(0.25 * 32767); // 8192
      // Once filter settles (after ~60 output samples), DC must lock smoothly within +-1 LSB
      for (let i = 100; i < 1280; i++) {
        expect(Math.abs(collected[i] - expectedInt16)).toBeLessThanOrEqual(1);
      }
    }
  });

  it('verifies impulse timeline alignment at sample index 0 (zero 1-sample shift)', () => {
    const resampler = new StreamingAudioResampler(48000);
    const collected: number[] = [];
    resampler.onFrame = (pcm) => {
      for (let i = 0; i < pcm.length; i++) collected.push(pcm[i]);
    };

    const q0 = new Float32Array(128);
    q0[0] = 1.0; // Unit impulse at t = 0.0
    resampler.processQuantum(q0);
    for (let q = 1; q < 30; q++) {
      resampler.processQuantum(new Float32Array(128));
    }

    // At m = 0 (n = 0), filtered output is b0[0] = 0.09435629 -> 3092 Int16
    expect(collected[0]).toBe(Math.round(CHEBY2_48K_SOS[0][0] * 32767));
    // Peak energy of 6th-order Chebyshev Type II impulse response is at n=3 => m=1 (~8826)
    expect(collected[1]).toBeGreaterThan(8800);
  });

  it('verifies 48 kHz 3-quanta sample count (43 + 42 + 43 = 128) and exact 3:1 long-run count', () => {
    const resampler = new StreamingAudioResampler(48000);
    const perQuantumCounts: number[] = [];
    let prev = 0;
    for (let q = 0; q < 3; q++) {
      resampler.processQuantum(new Float32Array(128));
      perQuantumCounts.push(resampler.outputIndex - prev);
      prev = resampler.outputIndex;
    }
    expect(perQuantumCounts).toEqual([43, 42, 43]);
    expect(perQuantumCounts.reduce((a, b) => a + b, 0)).toBe(128);

    // Long run: 300 quanta * 128 = 38400 samples @ 48 kHz = exactly 10 frames (12800 samples @ 16 kHz)
    resampler.reset();
    const frames: Int16Array[] = [];
    resampler.onFrame = (pcm) => frames.push(pcm);
    for (let q = 0; q < 300; q++) {
      resampler.processQuantum(new Float32Array(128));
    }
    expect(frames.length).toBe(10);
    expect(resampler.outputIndex).toBe(0);
  });

  it('verifies exact long-run output sample counts and rounding behavior for 44.1 kHz and 96 kHz', () => {
    for (const fs of [44100, 96000]) {
      const ratio = fs / 16000;
      const resampler = new StreamingAudioResampler(fs);
      let frameCount = 0;
      resampler.onFrame = (pcm) => {
        expect(pcm.length).toBe(1280);
        frameCount++;
      };

      const numQuanta = 500;
      const totalInputSamples = numQuanta * 128;
      for (let q = 0; q < numQuanta; q++) {
        resampler.processQuantum(new Float32Array(128));
      }

      const totalOutputSamples = frameCount * 1280 + resampler.outputIndex;
      // With causal lookahead stopping strictly before (totalInputSamples - 1),
      // exact emitted count is ceil((totalInputSamples - 1) / ratio)
      const expectedTotal = Math.ceil((totalInputSamples - 1) / ratio);
      expect(totalOutputSamples).toBe(expectedTotal);
    }
  });

  it('preserves 1 kHz sine frequency and amplitude with phase continuity across block boundaries', () => {
    for (const fs of [44100, 48000, 96000]) {
      const resampler = new StreamingAudioResampler(fs);
      const samples: number[] = [];
      resampler.onFrame = (pcm) => {
        for (let i = 0; i < pcm.length; i++) samples.push(pcm[i] / 32767.0);
      };

      const amp = 0.5;
      const freq = 1000.0;
      const totalQuanta = fs === 96000 ? 120 : 60;
      let globalN = 0;
      for (let q = 0; q < totalQuanta; q++) {
        const buf = new Float32Array(128);
        for (let n = 0; n < 128; n++) {
          buf[n] = amp * Math.sin((2 * Math.PI * freq * globalN++) / fs);
        }
        resampler.processQuantum(buf);
      }

      expect(samples.length).toBeGreaterThanOrEqual(1280);
      // Verify steady-state amplitude preservation (~0.5, linear interp attenuation at 1 kHz / 44.1k is < 1.5%)
      const ss = samples.slice(200, 1280);
      const peak = Math.max(...ss.map(Math.abs));
      expect(peak).toBeGreaterThan(0.47);
      expect(peak).toBeLessThanOrEqual(0.51);

      // Verify phase continuity & frequency via positive zero-crossings: 1000 Hz over 1080 samples @ 16 kHz = 67.5 ms => ~67-68 crossings
      let zeroCrossings = 0;
      for (let i = 1; i < ss.length; i++) {
        if (ss[i - 1] <= 0 && ss[i] > 0) zeroCrossings++;
      }
      const measuredFreq = (zeroCrossings / ss.length) * 16000;
      expect(Math.abs(measuredFreq - freq)).toBeLessThan(20);

      // Check adjacent sample max jump: max |dx/dn| for 0.5 * sin(2*pi*1000/16000*n) <= 0.5 * 2*pi/16 = 0.1963
      for (let i = 1; i < ss.length; i++) {
        expect(Math.abs(ss[i] - ss[i - 1])).toBeLessThan(0.22);
      }
    }
  });

  it('safely neutralizes NaN/Infinity inputs and saturates out-of-range samples without poisoning filter state', () => {
    const resampler = new StreamingAudioResampler(48000);
    const out: number[] = [];
    resampler.onFrame = (pcm) => {
      for (let i = 0; i < pcm.length; i++) out.push(pcm[i]);
    };

    // Inject NaN and +/-Infinity in quantum 0
    const bad = new Float32Array(128).fill(0.25);
    bad[10] = Number.NaN;
    bad[20] = Number.POSITIVE_INFINITY;
    bad[30] = Number.NEGATIVE_INFINITY;
    resampler.processQuantum(bad);

    // Inject extreme clipping values
    for (let q = 1; q < 30; q++) {
      resampler.processQuantum(new Float32Array(128).fill(q % 2 === 0 ? 5.0 : -5.0));
    }

    expect(out.length).toBe(1280);
    for (const v of out) {
      expect(Number.isFinite(v)).toBe(true);
      expect(v).toBeGreaterThanOrEqual(-32768);
      expect(v).toBeLessThanOrEqual(32767);
    }

    // Now test clean reset & restart after poisoning
    resampler.reset();
    out.length = 0;
    for (let q = 0; q < 30; q++) {
      resampler.processQuantum(new Float32Array(128).fill(0.25));
    }
    expect(out.length).toBe(1280);
    expect(Math.abs(out[1279] - Math.round(0.25 * 32767))).toBeLessThanOrEqual(1);
  });

  it('demonstrates filter amplitude attenuation (-24 dB) vs phase-dependent Nyquist RMS at 8.0 kHz', () => {
    const numSamples = 4800; // 100 ms @ 48 kHz
    const measureOutputRms = (phaseRad: number) => {
      const resampler = new StreamingAudioResampler(48000);
      const samples: number[] = [];
      resampler.onFrame = (pcm) => {
        for (let i = 0; i < pcm.length; i++) samples.push(pcm[i] / 32767.0);
      };
      const buf = new Float32Array(numSamples);
      for (let i = 0; i < numSamples; i++) {
        buf[i] = Math.cos((2 * Math.PI * 8000 * i) / 48000 + phaseRad);
      }
      for (let i = 0; i + 128 <= numSamples; i += 128) {
        resampler.processQuantum(buf.subarray(i, i + 128));
      }
      const ss = samples.slice(200);
      return Math.sqrt(ss.reduce((acc, v) => acc + v * v, 0) / ss.length);
    };

    const inputRms = Math.SQRT1_2; // 1 / sqrt(2)
    // Sample multiple initial phases: RMS of alternating Nyquist samples varies with cos(phase + H_phase),
    // with theoretical upper bound sqrt(2) * |H(8k)| = -24.0000 dB + 3.0103 dB = -20.9897 dB.
    const rmsValues = [0, 0.4, 0.8, 1.2, 1.57].map(measureOutputRms);
    const maxRmsDb = 20 * Math.log10(Math.max(...rmsValues) / inputRms);
    const minRmsDb = 20 * Math.log10(Math.min(...rmsValues) / inputRms);

    // Filter transfer function at 8000 Hz is -24.0000 dB; worst-case Nyquist RMS must not exceed -20.9 dB
    expect(maxRmsDb).toBeLessThanOrEqual(-20.9);
    // And favorable phases attenuate significantly more
    expect(minRmsDb).toBeLessThan(maxRmsDb - 3.0);
  });
});
