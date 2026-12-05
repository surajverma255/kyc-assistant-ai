"use strict";
// Fake-document generator for the demo. Everything here is synthetic: random names from a short
// list, random numbers, a watermark on every image. The document is drawn on a <canvas> in the
// browser, so the server needs no image library and no real document ever exists.

const DocGen = (() => {
  const FIRST = ["RAHUL", "PRIYA", "ARJUN", "MEERA", "KAVYA", "ROHAN", "NEHA", "VIKRAM", "ISHA",
    "SANJAY", "TANVI", "KARAN", "DIVYA", "AMIT", "POOJA", "NIKHIL", "SNEHA", "ADITYA", "RIYA", "MANISH"];
  const LAST = ["VERMA", "NAIR", "IYER", "KAPOOR", "MEHTA", "REDDY", "JOSHI", "BHATT", "SINGH", "DESAI",
    "PILLAI", "CHOPRA", "MALHOTRA", "GUPTA", "SAXENA", "KULKARNI", "BANERJEE", "RAO", "SETHI", "TRIVEDI"];
  const MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const TITLES = { passport: "PASSPORT", national_id: "NATIONAL IDENTITY CARD", driving_licence: "DRIVING LICENCE" };
  const WATCHLIST = [   // fictional entries that also exist in the server's synthetic watchlist
    { name: "VIKTOR MOROZOV", dob: [1968, 5, 2] },
    { name: "MUHAMMAD AL-RASHID", dob: [1972, 9, 30] },
  ];

  const rnd = (n) => Math.floor(Math.random() * n);
  const pick = (a) => a[rnd(a.length)];
  const digits = (n) => Array.from({ length: n }, () => rnd(10)).join("");
  const dateFmt = ([y, m, d]) => `${String(d).padStart(2, "0")}-${MON[m - 1]}-${y}`;

  function todayPlus(years, extraDays = 0) {
    const t = new Date();
    const d = new Date(t.getFullYear() + years, t.getMonth(), t.getDate() + extraDays);
    return [d.getFullYear(), d.getMonth() + 1, d.getDate()];
  }
  const shift = ([y, m, d], years) => [y + years, m, Math.min(d, 28)];

  const numberFor = {
    passport: () => pick("ABCDEFGHJKLMNPRSTUVWXYZ".split("")) + digits(7),
    national_id: () => { const n = String(2 + rnd(8)) + digits(11); return `${n.slice(0, 4)} ${n.slice(4, 8)} ${n.slice(8)}`; },
    driving_licence: () => pick(["MH", "KA", "DL", "TN", "GJ"]) + digits(2) + String(2005 + rnd(15)) + digits(7),
  };

  // Each scenario edits a valid base document. `tests` is shown to the visitor.
  const SCENARIOS = {
    perfect: { label: "Perfect: every field valid",
      tests: "Nothing wrong. The checks pass; the outcome then depends on the details you give in the chat." },
    expired: { label: "Expired document",
      tests: "Rule DOC_EXPIRED. Customer is asked for a valid document; staff see a hard-fail rejection.",
      apply: (d) => { d.expiry = todayPlus(-1, -rnd(300)); d.issue = shift(d.expiry, -10); } },
    underage: { label: "Applicant under 18",
      tests: "Rule UNDERAGE. Customer sees a neutral 'can't continue online'; staff see the reason.",
      apply: (d) => { d.dob = todayPlus(-(12 + rnd(5)), -rnd(200)); } },
    implausible_age: { label: "Implausible age (born ~1890)",
      tests: "Rule AGE_IMPLAUSIBLE. Goes to a human instead of being trusted.",
      apply: (d) => { d.dob = [1880 + rnd(15), 1 + rnd(12), 1 + rnd(27)]; } },
    missing_expiry: { label: "Missing: expiry date",
      tests: "The model must return null, not guess. Case goes to manual review.",
      apply: (d) => { d.expiry = null; } },
    missing_dob: { label: "Missing: date of birth",
      tests: "A required field is absent, so the case goes to manual review.",
      apply: (d) => { d.dob = null; } },
    missing_number: { label: "Missing: document number",
      tests: "No ID number to verify. Manual review.",
      apply: (d) => { d.number = null; } },
    bad_id_format: { label: "Wrong ID number format",
      tests: "Rule ID_FORMAT. The number is never 'corrected'; a human checks the original.",
      apply: (d) => { d.number = d.number.replace(/\s/g, "").slice(0, -2); } },
    name_noise: { label: "Name with OCR-style damage",
      tests: "Rule NAME_OCR_NOISE (mixed case inside a name). Manual review.",
      apply: (d) => {
        const first = d.name.split(" ")[0];
        const i = 1 + rnd(Math.max(first.length - 2, 1));
        d.name = first.slice(0, i) + first[i].toLowerCase() + first.slice(i + 1) + d.name.slice(first.length);
      } },
    dates_inconsistent: { label: "Issue date after expiry date",
      tests: "Rule DATES_INCONSISTENT. Manual review.",
      apply: (d) => { d.issue = todayPlus(2); d.expiry = todayPlus(1); } },
    unknown_type: { label: "Document type not stated",
      tests: "Rule DOC_TYPE_UNKNOWN. The model must not guess the type. Manual review.",
      apply: (d) => { d.title = ""; } },
    watchlist: { label: "Name on the test watchlist",
      tests: "Staff see an escalation to compliance. The customer sees only 'being reviewed' (no tipping-off).",
      apply: (d) => { const w = pick(WATCHLIST); d.name = w.name; d.dob = w.dob.slice(); } },
  };

  function build(scenarioKey, typeKey) {
    const type = typeKey === "any" ? pick(["passport", "passport", "driving_licence", "national_id"]) : typeKey;
    const issue = todayPlus(-(1 + rnd(6)), -rnd(300));
    const d = {
      type, title: TITLES[type],
      name: `${pick(FIRST)} ${pick(LAST)}`,
      dob: todayPlus(-(22 + rnd(38)), -rnd(300)),
      number: numberFor[type](),
      issue, expiry: shift(issue, type === "driving_licence" ? 20 : 10),
      nationality: type === "driving_licence" ? null : "INDIAN",
    };
    const scn = SCENARIOS[scenarioKey];
    if (scn.apply) scn.apply(d);
    const rows = [["Name", d.name], ["Date of Birth", d.dob && dateFmt(d.dob)], ["Document No", d.number],
      ["Date of Issue", d.issue && dateFmt(d.issue)], ["Date of Expiry", d.expiry && dateFmt(d.expiry)],
      ["Nationality", d.nationality]].filter(([, v]) => v);
    return { title: d.title, rows, scenario: scenarioKey, type };
  }

  function generate(scenarioKey, typeKey = "any") {
    const key = scenarioKey === "surprise" ? pick(Object.keys(SCENARIOS)) : scenarioKey;
    return build(key, typeKey);
  }

  // Layout tuned so the free OCR engine reads rows cleanly: wide gaps between words, one row per
  // field. The card is 1000 px wide on purpose: the server limits the detector to ~1000 px (memory on a
  // free host), so the text is drawn large enough to be read at native size, with no downscaling.
  function render(doc, canvas) {
    const W = 1000, TOP = 104, ROW = 92, H = TOP + 30 + ROW * doc.rows.length + 54;
    canvas.width = W; canvas.height = H;
    const g = canvas.getContext("2d");
    g.textBaseline = "top";
    g.fillStyle = "#ffffff"; g.fillRect(0, 0, W, H);
    g.fillStyle = "#dbe5ff"; g.fillRect(0, 0, W, TOP); g.fillStyle = "#1f3a8a"; g.fillRect(0, TOP - 7, W, 7);
    g.fillStyle = "#0b1b4d"; g.font = "bold 50px Arial, Helvetica, sans-serif";
    let tx = 30;                                    // title drawn word by word, like the values
    for (const word of doc.title.trim().split(/\s+/)) {
      g.fillText(word, tx, 24);
      tx += g.measureText(word).width + 22;
    }
    const X = 330;
    let y = TOP + 30;
    for (const [label, value] of doc.rows) {
      g.fillStyle = "#555555"; g.font = "30px Arial, Helvetica, sans-serif"; g.fillText(`${label}:`, 30, y + 4);
      g.fillStyle = "#000000";
      const words = String(value).split(" ");
      let size = 44;                                // shrink only if a long name would run off the card
      for (; size > 30; size -= 2) {
        g.font = `${size}px Arial, Helvetica, sans-serif`;
        const total = words.reduce((s, w) => s + g.measureText(w).width, 0) + 34 * (words.length - 1);
        if (X + total <= W - 24) break;
      }
      let x = X;
      for (const word of words) {
        g.fillText(word, x, y);
        x += g.measureText(word).width + 34;
      }
      y += ROW;
    }
    g.fillStyle = "#b42318"; g.font = "bold 24px Arial, Helvetica, sans-serif";
    g.fillText("SAMPLE - SYNTHETIC DATA - NOT A REAL DOCUMENT", 30, H - 40);
  }

  // The same fields as plain text, in the shape the OCR step would have produced.
  function toText(doc) {
    return [doc.title, ...doc.rows.map(([label, value]) => `${label}: ${value}`),
      "SAMPLE - SYNTHETIC DATA - NOT A REAL DOCUMENT"].join("\n");
  }

  const toBlob = (canvas) => new Promise((resolve) => canvas.toBlob(resolve, "image/png"));

  return { SCENARIOS, generate, render, toBlob, toText };
})();
