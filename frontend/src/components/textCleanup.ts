const LATEX_UNIT_SPAN_RE =
  /\$(?!\s)([^$\n]*?(?:\\(?:text|mathrm|mathbf)\{|\\mu\b|_(?:\{?(?:2\.5|10|2)\}?)|\^(?:\{?[23]\}?))[^$\n]*?)\$/g;

const SUP_MAP: Record<string, string> = {
  "0": "⁰",
  "1": "¹",
  "2": "²",
  "3": "³",
  "4": "⁴",
  "5": "⁵",
  "6": "⁶",
  "7": "⁷",
  "8": "⁸",
  "9": "⁹",
  "+": "⁺",
  "-": "⁻",
};

const SUB_MAP: Record<string, string> = {
  "0": "₀",
  "1": "₁",
  "2": "₂",
  "3": "₃",
  "4": "₄",
  "5": "₅",
  "6": "₆",
  "7": "₇",
  "8": "₈",
  "9": "₉",
};

function mapChars(raw: string, table: Record<string, string>): string {
  return raw
    .split("")
    .map((ch) => table[ch] ?? ch)
    .join("");
}

/** Convert inline LaTeX environmental unit spans (e.g., `$\text{CO}_2\text{e}$`) to plain Unicode text. */
export function normalizeLatexUnits(markdown: string): string {
  return markdown.replace(LATEX_UNIT_SPAN_RE, (_full, inner: string) => {
    const cleaned = inner
      .replace(/\\mu\b/g, "µ")
      .replace(/\\(?:text|mathrm|mathbf)\{([^{}]*)\}/g, "$1")
      .replace(/\\[,;\s]/g, " ")
      .replace(/_\{2\.5\}|_2\.5/g, "₂.₅")
      .replace(/_\{10\}|_10/g, "₁₀")
      .replace(/_\{2\}|_2/g, "₂")
      .replace(/\^\{2\}|\^2/g, "²")
      .replace(/\^\{3\}|\^3/g, "³")
      .replace(/\s+/g, " ")
      .trim();
    return cleaned;
  });
}

/** Convert `<sup>...</sup>` and `<sub>...</sub>` tags to Unicode without raw HTML rendering. */
export function convertHtmlSupSub(text: string): string {
  return text
    .replace(/<sup>([^<]{1,8})<\/sup>/gi, (_full, inner: string) => {
      const trimmed = inner.trim();
      return /^[0-9+-]+$/.test(trimmed) ? mapChars(trimmed, SUP_MAP) : trimmed;
    })
    .replace(/<sub>([^<]{1,8})<\/sub>/gi, (_full, inner: string) => {
      const trimmed = inner.trim();
      return /^[0-9]+$/.test(trimmed) ? mapChars(trimmed, SUB_MAP) : trimmed;
    })
    .replace(/<\/?(?:sup|sub)\b[^>]*>?$/gi, "");
}

/** Format raw PER chunk snippets into clean multi-line Markdown for the Grounded Sources drawer. */
export function prettifySourceSnippet(raw: string): string {
  let formatted = normalizeLatexUnits(convertHtmlSupSub(raw)).trim();
  // Clean partial `<sup...` / `<sub...` left before a trailing ellipsis.
  formatted = formatted.replace(/<\/?(?:sup|sub)\b[^>.]*(\.\.\.)?$/i, "$1").trim();
  // Restore line breaks before inline Markdown headings or ` - **Label**` list items.
  formatted = formatted.replace(/\s+(#{1,4}\s+)/g, "\n\n$1");
  formatted = formatted.replace(/\s+-\s+(\*\*)/g, "\n- $1");

  // Strip an unclosed trailing `**` left behind by character truncation.
  const lines = formatted.split("\n");
  const lastIdx = lines.length - 1;
  if (lastIdx >= 0) {
    const matches = lines[lastIdx].match(/\*\*/g);
    if (matches && matches.length % 2 === 1) {
      const pos = lines[lastIdx].lastIndexOf("**");
      lines[lastIdx] = `${lines[lastIdx].slice(0, pos)}${lines[lastIdx].slice(pos + 2)}`;
    }
  }
  return lines.join("\n").trim();
}
