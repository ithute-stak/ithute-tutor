// Decorative campus in the Maloti foothills.
export function Campus() {
  return <svg viewBox="0 0 560 344" aria-hidden="true" focusable="false" width="100%">
    <defs>
      <linearGradient id="hill" x2="0" y2="1">
        <stop stopColor="#218a87"/><stop offset="1" stopColor="#084856"/>
      </linearGradient>
      <linearGradient id="sun" x2="0" y2="1">
        <stop stopColor="#ffe095"/><stop offset="1" stopColor="#ffa873"/>
      </linearGradient>
      <g id="tree">
        <path fill="#0e6260" d="M0 2Q-34 0 0-80Q33-2 0 2"/>
        <path fill="#36b393" d="M0 2Q33-2 0-80Z"/>
        <path stroke="#063b43" strokeWidth="3" d="M0 17V-42m0 24 8-10"/>
      </g>
      <g id="window">
        <path d="M0 0h20v30H0z" fill="#125062"/>
        <path d="M2 17h16v11H2z" fill="#ffcb85"/>
        <path d="M10 0v30M0 15h20" stroke="#45898b" strokeWidth="2"/>
      </g>
    </defs>
    <circle cx="405" cy="112" r="96" fill="#ffd499" opacity=".07"/>
    <circle cx="405" cy="112" r="78" fill="#ffd499" opacity=".12"/>
    <circle cx="405" cy="112" r="62" fill="url(#sun)"/>
    <path d="M82 69q12-7 23 4 8-13 22-12m22-24q8-4 16 4 6-10 16-9m45 48q8-5 16 2 7-10 18-9" fill="none" stroke="#a9e9da" strokeWidth="3" strokeLinecap="round"/>
    <path fill="#368e92" d="M0 119 44 104 64 108 109 83 175 134 210 120 298 167 342 143 360 148 418 103 437 109 495 64 560 108V344H0Z"/>
    <path fill="#87cdc0" d="m462 90 33-26 41 28-29-10-9 4-6-8-14 11-1-6ZM78 100l31-17 32 25-29-13-9 6-6-5Z"/>
    <path fill="#1a747a" d="m0 156 74-32 91 29 53-16 86 48 100-43 37 9 119-46v239H0Z"/>
    <path fill="url(#hill)" d="M0 170Q109 145 253 220Q410 148 560 164V344H0Z"/>
    <path fill="#41b391" d="M0 280Q201 205 560 268V344H0Z"/>
    <use href="#tree" transform="translate(440 240) scale(1.27)"/>
    <use href="#tree" transform="translate(475 236) scale(.85)"/>
    <use href="#tree" transform="translate(103 240) scale(1.2)"/>
    <path fill="#fcede0" d="M125 182H414V258H125Z"/>
    <path fill="#ffc887" d="M125 182H414V204H125Z"/>
    <path fill="#ed8e56" d="M143 152H397L427 192H113Z"/>
    <path stroke="#0d4454" strokeWidth="8" d="M112 193H427"/>
    {[143,177,211,308,342,376].map(x=><use key={x} href="#window" x={x} y="211"/>)}
    <path fill="#fff6df" d="m223 163 47-43 47 43v98h-94Z"/>
    <path stroke="#073c49" strokeWidth="4" d="M270 128V75"/>
    <path fill="#ffbc60" d="M272 75q14-6 34 3l-8 8 8 9q-18-6-34-2Z"/>
    <path fill="none" stroke="#123849" strokeWidth="10" d="m211 170 59-53 59 53"/>
    <circle cx="270" cy="169" r="16" fill="#ffdc96" stroke="#166065" strokeWidth="4"/>
    <path fill="none" stroke="#15535a" strokeWidth="3" d="M270 158v11l7 4"/>
    <path fill="#125062" d="M250 262v-42a20 20 0 0 1 40 0v42Z"/>
    <path stroke="#5bad9d" strokeWidth="2" d="M270 201v61m-20-39h40"/>
    <path fill="#ffd08a" d="M246 258h48v6h6v6h-60v-6h6Z"/>
    <path fill="#faddaa" d="M241 270h59Q424 299 306 344H134q229-47 107-74"/>
    <path fill="#0e7667" d="M0 249q139-4 224 75L0 344Zm560 5q-112 5-192 90h192Z"/>
    <use href="#tree" transform="translate(61 286) scale(1.68)"/>
    <use href="#tree" transform="translate(105 295)"/>
    <use href="#tree" transform="translate(526 298) scale(1.68)"/>
    <path fill="#073c49" d="M0 282q131 26 183 62H0Zm560-13q-134 26-169 75h169Z"/>
  </svg>
}
