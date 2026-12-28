export function Hero() {
  return (
    <header className="hero">
      <div>
        <h1>
          Inspect before you <em>execute.</em>
        </h1>
        <p>
          Review code, dependencies and agent instructions
          <br />
          before you run an unfamiliar repository.
        </p>
      </div>
      <svg className="blueprint" viewBox="0 0 420 190" aria-hidden="true">
        <defs>
          <pattern
            id="grid"
            patternUnits="userSpaceOnUse"
            width="24"
            height="24"
          >
            <path
              d="M24 0H0V24"
              stroke="#23416b"
              fill="none"
              strokeWidth=".75"
            />
          </pattern>
          <linearGradient id="fade">
            <stop stopColor="white" stopOpacity="0" />
            <stop offset=".5" stopColor="white" />
            <stop offset="1" stopColor="white" stopOpacity=".4" />
          </linearGradient>
          <mask id="wash">
            <rect width="420" height="190" fill="url(#fade)" />
          </mask>
          <path
            id="shield"
            d="M251 18 317 43V84Q317 134 251 173Q185 134 185 84V43Z"
          />
        </defs>
        <g mask="url(#wash)">
          <rect width="420" height="190" fill="url(#grid)" />
          <g stroke="#38629b" fill="none">
            <circle cx="251" cy="95" r="87" strokeDasharray="2 5" />
            <circle cx="251" cy="95" r="109" strokeDasharray="48 16 3 3" />
            <path d="M45 48H129L158 77H220 M0 120H133L158 95H204 M128 168H160L195 133H253 M300 65H342L371 36H410 M300 105H374L395 126H430 M288 124H331L362 155H406" />
          </g>
          {[
            [129, 48],
            [133, 120],
            [160, 168],
            [371, 36],
            [374, 105],
            [362, 155],
            [164, 95],
            [338, 95],
          ].map(([cx, cy], i) => (
            <circle
              key={i}
              cx={cx}
              cy={cy}
              r="3.5"
              fill={i % 2 ? "#F4C542" : "#629bea"}
              stroke="#14243D"
            />
          ))}
        </g>
        <use
          href="#shield"
          fill="#102d57"
          stroke="#3464aa"
          transform="translate(9 1)"
        />
        <use href="#shield" fill="#14294a" stroke="#5487ca" strokeWidth="1.5" />
        <path d="M251 19 316 44V84Q316 133 251 172Z" fill="#0f1d36" />
        <path
          fill="#F4C542"
          d="M251 30 306 51V81H294V59L251 43 208 59V84Q208 119 251 146Q284 125 292 98H305Q298 134 251 160Q196 129 196 84V51Z"
        />
        <path
          fill="#FFE39A"
          d="M251 30V43L208 59V84Q208 119 251 146V160Q196 129 196 84V51Z M227 81H283L275 98H227Z"
        />
      </svg>
    </header>
  );
}
