import React from 'react';

interface AiraRobotProps {
  size?: number;
}

export const AiraRobot: React.FC<AiraRobotProps> = ({ size = 180 }) => {
  return (
    <div className="aira-robot-container" style={{ width: size, height: size }}>
      {/* Ambient background glow */}
      <div className="robot-ambient-glow" />

      {/* Futuristic 3D-styled SVG Robot */}
      <svg
        className="robot-svg-visual"
        viewBox="0 0 200 200"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        style={{ width: '100%', height: '100%' }}
      >
        <defs>
          {/* Gradients for shiny 3D futuristic body */}
          <radialGradient id="haloGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#38bdf8" stopOpacity="0.8" />
            <stop offset="60%" stopColor="#2563eb" stopOpacity="0.3" />
            <stop offset="100%" stopColor="#1e293b" stopOpacity="0" />
          </radialGradient>

          <linearGradient id="bodyMetallic" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="25%" stopColor="#cbd5e1" />
            <stop offset="70%" stopColor="#64748b" />
            <stop offset="100%" stopColor="#1e293b" />
          </linearGradient>

          <linearGradient id="visorGlass" x1="0%" y1="0%" x2="0%" y2="100%">
            <stop offset="0%" stopColor="#0b132b" />
            <stop offset="100%" stopColor="#050814" />
          </linearGradient>

          <linearGradient id="cyanAccent" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor="#67e8f9" />
            <stop offset="100%" stopColor="#0284c7" />
          </linearGradient>

          <filter id="eyeGlowFilter" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="3.5" result="coloredBlur" />
            <feMerge>
              <feMergeNode in="coloredBlur" />
              <feMergeNode in="coloredBlur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Outer Orbiting Halo Ring */}
        <circle
          cx="100"
          cy="100"
          r="88"
          stroke="url(#haloGlow)"
          strokeWidth="3"
          strokeDasharray="12 8"
          className="robot-halo-ring"
        />

        {/* Head Chassis / Helmet */}
        <ellipse cx="100" cy="95" rx="55" ry="46" fill="url(#bodyMetallic)" />
        <ellipse cx="100" cy="94" rx="53" ry="44" fill="#0f172a" />

        {/* Visor Screen */}
        <ellipse cx="100" cy="95" rx="44" ry="32" fill="url(#visorGlass)" stroke="#38bdf8" strokeWidth="1.5" />

        {/* Robot Ears / Headsets */}
        <rect x="36" y="82" width="10" height="26" rx="5" fill="url(#cyanAccent)" />
        <circle cx="41" cy="95" r="3" fill="#ffffff" />
        <rect x="154" y="82" width="10" height="26" rx="5" fill="url(#cyanAccent)" />
        <circle cx="159" cy="95" r="3" fill="#ffffff" />

        {/* Glowing Eyes */}
        <g filter="url(#eyeGlowFilter)" className="robot-eyes-glow">
          <ellipse cx="82" cy="93" rx="7.5" ry="9" fill="#38bdf8" />
          <ellipse cx="118" cy="93" rx="7.5" ry="9" fill="#38bdf8" />
          {/* Eye Sparkles */}
          <circle cx="80" cy="90" r="2.5" fill="#ffffff" />
          <circle cx="116" cy="90" r="2.5" fill="#ffffff" />
        </g>

        {/* Friendly Mouth Arc */}
        <path
          d="M 90 108 Q 100 115 110 108"
          stroke="#38bdf8"
          strokeWidth="2.5"
          strokeLinecap="round"
          fill="none"
          filter="url(#eyeGlowFilter)"
        />

        {/* Antennas / Top Crown */}
        <rect x="97" y="38" width="6" height="14" rx="3" fill="url(#cyanAccent)" />
        <circle cx="100" cy="36" r="6" fill="#38bdf8" filter="url(#eyeGlowFilter)" className="robot-beacon" />

        {/* Floating Neck / Torso Pod */}
        <ellipse cx="100" cy="148" rx="32" ry="14" fill="#1e293b" />
        <path
          d="M 72 150 C 72 138 128 138 128 150 L 122 170 C 122 178 78 178 78 170 Z"
          fill="url(#bodyMetallic)"
        />
        {/* Glowing Energy Core on Chest */}
        <circle cx="100" cy="158" r="6" fill="#38bdf8" filter="url(#eyeGlowFilter)" />
      </svg>
    </div>
  );
};
