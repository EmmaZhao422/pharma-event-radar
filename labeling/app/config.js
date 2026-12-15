/* Pharma Event Radar: what the labeling page asks. Engine: label.js.
   The 17 event types are `event_radar.taxonomy.EventType`; the one-line definitions
   paraphrase "How to label" in gold/README.md and the rule comments in
   src/event_radar/classify/lfs.py (written 2026-12-14 by Claude, an AI model; a person
   who disagrees with a definition should change it here AND in gold/README.md).
   tests/test_human_labels.py checks that the option values equal the taxonomy. */
window.LABEL_CONFIG = {
  project: "pharma-event-radar",
  short: "event-radar",
  sheet: "sheet.json",
  themeKey: "radar-theme",
  display: [
    { key: "publisher", label: "Source" },
    { key: "date", label: "Date" }
  ],
  summaryKey: "summary",
  summaryLabel: "Stored summary (an excerpt kept by the pipeline, not the full text)",
  summaryEmpty: "(no summary stored: open the source)",
  linkLabel: "Open the original source ↗",
  fields: [
    { id: "relevant", kind: "single", label: "About the obesity / GLP-1 market?",
      hint: "Yes if the item concerns obesity or incretin drugs, their makers or their market. If no, the event type is usually “other”.",
      options: [{ v: "y", label: "Yes" }, { v: "n", label: "No" }] },
    { id: "event_type", kind: "single", label: "Event type",
      hint: "Exactly one. Label what the item is. Never use the share-price reaction to decide.",
      options: [
        { v: "regulatory_approval", label: "Regulatory approval", def: "An approval that has happened (FDA, EC, other agency), or a positive CHMP opinion. Filings, PDUFA dates and expectations are “other”." },
        { v: "regulatory_rejection_crl", label: "Rejection / CRL", def: "Complete response letter, refusal to file, negative opinion, an agency declines to approve." },
        { v: "label_change", label: "Label change", def: "The prescribing information changed: new indication text, warning, boxed warning, labeling supplement." },
        { v: "safety_communication", label: "Safety communication", def: "A regulator warns, alerts or reviews a risk (also counterfeit or unapproved product warnings, warning letters)." },
        { v: "recall", label: "Recall", def: "A product recall or market withdrawal." },
        { v: "shortage_supply", label: "Shortage / supply", def: "A shortage starts, continues or is resolved; supply constraints; a product is discontinued." },
        { v: "trial_readout_positive", label: "Trial readout: positive", def: "Results announced and the pre-specified primary endpoint was met." },
        { v: "trial_readout_negative", label: "Trial readout: negative", def: "Results announced and the primary endpoint was missed, or development stopped for lack of efficacy." },
        { v: "trial_readout_mixed", label: "Trial readout: mixed", def: "Endpoint met, but the release or the source itself describes a shortfall against expectations." },
        { v: "trial_status_change", label: "Trial status change", def: "A trial starts, first patient dosed, enrolment complete, paused, terminated, clinical hold. No results yet." },
        { v: "deal_licensing_mna", label: "Deal / licensing / M&A", def: "Acquisition, merger, licensing or collaboration agreement, tender offer." },
        { v: "pricing_access_policy", label: "Pricing / access / policy", def: "Price changes, coverage and reimbursement (Medicare, insurers, NICE), compounding rules, tariffs, government price deals." },
        { v: "litigation", label: "Litigation", def: "Lawsuits, court rulings, patent disputes, settlements, subpoenas." },
        { v: "manufacturing_capacity", label: "Manufacturing capacity", def: "Investment in, or expansion or opening of, plants and production capacity." },
        { v: "financial_guidance", label: "Financial results / guidance", def: "Quarterly or annual results, sales figures, outlook, guidance changes, restructuring with job cuts." },
        { v: "scientific_publication", label: "Scientific publication", def: "A journal article, cohort study, meta-analysis or real-world study (not a company's top-line announcement)." },
        { v: "other", label: "Other", def: "None of the above: management changes, financings, share buy-backs, meetings, commentary, filings and expectations." }
      ] },
    { id: "polarity", kind: "entities", label: "For {name}, this event is…",
      hint: "Direction for this entity only (good news for one company can be bad for a rival). Decide from the text, before looking at any price.",
      options: [
        { v: "positive", label: "Positive" }, { v: "neutral", label: "Neutral" },
        { v: "negative", label: "Negative" }, { v: "cant_tell", label: "Can't tell" }
      ] }
  ],
  flags: [
    { id: "source_unreachable", key: "x", label: "Source unreachable (link broken, paywall or blocked): the questions become optional" },
    { id: "seen_machine_label", key: "c", label: "I had already seen the pipeline's label for this item" }
  ]
};
