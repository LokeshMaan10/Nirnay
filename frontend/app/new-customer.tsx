// The form for an own invented customer. Every value comes from the server; nothing is typed.

import type { Choice, Chosen } from "@/lib/api";

/** What the server expects: amount and day only together with a fee. */
export function defaults(choices: Choice[]): Chosen {
  return withFee(
    choices,
    Object.fromEntries(choices.map((c) => [c.name, c.needs_fee ? null : c.options[0].value])),
  );
}

function withFee(choices: Choice[], chosen: Chosen): Chosen {
  const next = { ...chosen };
  for (const c of choices) {
    if (!c.needs_fee) continue;
    next[c.name] = chosen.fee === "none" ? null : (chosen[c.name] ?? c.options[0].value);
  }
  return next;
}

export function NewCustomer(props: {
  choices: Choice[];
  chosen: Chosen;
  onChange: (chosen: Chosen) => void;
}) {
  const { choices, chosen } = props;
  return (
    <fieldset className="builder">
      <legend>Build your own customer</legend>
      <p className="notice">Invented customer. Please don&apos;t enter real details.</p>
      <div className="fields">
        {choices.map((c) =>
          c.needs_fee && chosen.fee === "none" ? null : (
            <label key={c.name}>
              {c.label}
              <select
                value={c.options.findIndex((o) => o.value === chosen[c.name])}
                onChange={(e) => {
                  const value = c.options[Number(e.target.value)].value;
                  props.onChange(withFee(choices, { ...chosen, [c.name]: value }));
                }}
              >
                {c.options.map((o, i) => (
                  <option key={o.label} value={i}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
          ),
        )}
      </div>
    </fieldset>
  );
}
