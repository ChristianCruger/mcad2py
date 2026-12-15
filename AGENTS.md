# AGENTS.md

Guidance for working in this repo.

## What this is

`mcad2py` converts PTC **Mathcad Prime** worksheets (`.mcdx`) into runnable Python —
a **Jupyter notebook** (primary) or a `.py` script. Units are preserved with **Pint**. The end
goal includes a Claude skill (`.claude/skills/read-mathcad/`) so Claude can read `.mcdx` files.

**Global skill copies:** the skill is also installed as plain copies (no symlink — no admin rights) at
`~/.claude/skills/read-mathcad/` (Claude Code) and `~/.gemini/config/skills/read-mathcad/` (Antigravity's
global customization root). After any change under `.claude/skills/read-mathcad/`, refresh **both**:
delete each global folder first, then `Copy-Item -Recurse .claude/skills/read-mathcad <dest>` for
`$HOME\.claude\skills\read-mathcad` and `$HOME\.gemini\config\skills\read-mathcad`
(without the delete, `Copy-Item` nests the new folder inside the old one).

A `.mcdx` is a zip of XML; the math is stored as an expression tree, so conversion walks that
tree into an IR and emits Python from it.

## Commands

```bash
pip install -e .                                    # install (deps: pint, nbformat, sympy, numpy, scipy, matplotlib, Pillow; pytest for tests)
mcad2py convert file.mcdx                           # -> file.ipynb
mcad2py convert file.mcdx -f py -o -                # -> stdout as .py
mcad2py build file.py -o new.mcdx                   # the reverse (experimental)
python -m mcad2py.cli convert file.mcdx   # same, without console-script install
pytest                                              # run the suite
```

## Architecture — a pipeline with an IR in the middle

```
.mcdx ─load─▶ regions ─parse─▶ IR (our AST) ─emit─▶ .ipynb / .py
                                    ▲
                              shape inference
```

The **IR is the key design choice**: it decouples XML parsing from code generation, so a future
`.xmcd` (Mathcad 15) front-end or a SymPy backend can be added without touching the other half.
When adding features, respect this boundary — parsers produce IR, backends consume IR.

| File | Role |
|------|------|
| [loader.py](mcad2py/loader.py) | Unzip `.mcdx`; return `worksheet.xml`, `result.xml`, XAML text packages, rels map |
| [parser/namespaces.py](mcad2py/parser/namespaces.py) | Namespace constants; `localname()` strips `{ns}` — **match on local name, not full URI** (Prime bumps version numbers) |
| [parser/expressions.py](mcad2py/parser/expressions.py) | Recursive XML→IR walk; identifier reading (subscripts/Greek), `sanitize()` |
| [parser/python_expr.py](mcad2py/parser/python_expr.py) | Python source→IR, via `ast` — the **write** path's front end; names resolve through a `symbol_table` built from the sheet |
| [parser/regions.py](mcad2py/parser/regions.py) | Worksheet→ordered regions; **sort by (top, left)** for reading order; collapsible `<Area>`s flattened away (their coords are area-relative) |
| [ir.py](mcad2py/ir.py) | Backend-agnostic node dataclasses |
| [shapes.py](mcad2py/shapes.py) | Post-parse IR pass: infers each name's shape across the sheet so Mathcad's one `·` splits into scalar `*` vs. `matmul` |
| [mapping.py](mcad2py/mapping.py) | Data tables: operators, builtins, constants, Greek, unit aliases |
| [units.py](mcad2py/units.py) | The one Pint registry generated modules and `const.py` share |
| [const.py](mcad2py/const.py) | Mathcad's built-in physical constants as importable Pint quantities |
| [runtime.py](mcad2py/runtime.py) | Helpers imported by generated code: the full angle-aware trig + hyperbolic families, the full vector/matrix family (`rows`/`identity`/`det`/`lsolve`/the norm & condition sets/the eigen set/`sort`…), the full statistics family (`median`/`mode`/`var`/`Var`/`percentile`/`histogram`/`corr`/`slope`/`Spear`…), the full probability-distribution family (`d`/`p`/`q`/`r` sets for `norm`/`t`/`weibull`/`unif`/`exp`/`gamma`/`beta`/`F`/`chisq`/`lnorm`/`logis`/`cauchy`/`geom`/`hypergeom`/`binom`/`nbinom`, plus `cnorm`), `col`/`arange`/`index_build`/`vec_set`/`vectorize`/`transpose`, `linterp` (unit-aware linear interp), the interpolation & prediction family (`lspline`/`pspline`/`cspline` + `interp`, `polyint`/`polyiter`/`polycoeff`, `rationalint`, `Thiele`/`Thielecoeff`, `predict`, and the least-squares B-spline trio `Spline2`/`Binterp`/`DWS` for a given knot vector), the outlier family
(`Grubbs`/`GrubbsClassic`/`ThreeSigma`/`trim`), `derivative` (Ridders) and `range_sum`, `integral` (scipy `quad`), `summation`, `solve_block` (scipy `fsolve`), `sample`/`plot_domain`/`plot_axis`/`plot_trace` (matplotlib plots) |
| [emit/codegen.py](mcad2py/emit/codegen.py) | Precedence-aware expression printer; shared by both backends. `header_lines(ws, source)` reads the generated module's imports **off the rendered body** — hence both backends build the body first |
| [emit/notebook_backend.py](mcad2py/emit/notebook_backend.py) | IR→`.ipynb`; region→cell; bare last line echoes result |
| [emit/py_backend.py](mcad2py/emit/py_backend.py) | IR→`.py`; evaluations become `print(...)` |
| [emit/mcdx_backend.py](mcad2py/emit/mcdx_backend.py) | IR→Mathcad `math50` XML — the **write** direction, for a tool that replaces a region's math rather than one number |
| [build_mcdx.py](mcad2py/build_mcdx.py) | The **reverse converter** behind `mcad2py build`: flat `.py` → IR (`Reader`) → a whole new `.mcdx` (`Writer`, which extends `mcdx_backend`). Prime needs the styles part in `templates/presentation.xml` |
| [convert.py](mcad2py/convert.py) | Orchestration: `convert_file` / `convert_worksheet` |

## Confirmed Prime schema

The full, detailed schema-to-IR mapping (namespaces, `<ml:define>`/`<ml:eval>`, operators, ranges,
vectors/matrices, programs/if, solve blocks, plots, controls, etc.) has moved to
[docs/mcdx-schema-notes.md](docs/mcdx-schema-notes.md) — read it before touching the parser or
adding support for a new XML construct.

## Conventions

- Generated trig uses runtime helpers (`tan(phi)`), not `math.tan(phi.to('rad').magnitude)`.
- Display units come from `unitOverride`; emit `x.to(ureg.<unit>)` for the echo (or `x / (<scale>)`
  when the override is a pure numeric scale like `10**-6` — see `_display`). With *no* override, an
  echo whose value contains a **division** is wrapped `disp(<expr>)` so a dimensionless-but-unreduced
  ratio (`mm²/m²`, `1/degree`) collapses the way Mathcad shows it. An override that is a scale *and*
  units (`10**-34 * kg·m²/s`, how Mathcad shows Planck's constant) reaches `disp` as a Pint **Quantity**
  rather than a Unit, and `disp` divides by it — `Quantity.to(<Quantity>)` would quietly use the units
  alone and drop the factor.
- Mathcad's built-in constants (`mapping.CONSTANTS`) are keyed by *display* name and looked up only for
  an id Prime labelled `CONSTANT`. That gating is what lets names as ordinary as `c`, `g`, `k`, `R`, `e`,
  `σ` sit in the table without capturing a worksheet's own variables. The physics set maps to **names
  imported from [const.py](mcad2py/const.py)** (`ℏ` → `hbar`), so a formula reads `m * c**2`; the import
  list comes from the IR's CONSTANT-labelled names, never from scanning the emitted text. Values are
  defined in **base SI** (`h` as `kg·m²/s`, not `J·s`), matching how `result.xml` caches them and how a
  scaled override divides down. Because they are pre-built Pint quantities, every generated module takes
  the one shared registry from [units.py](mcad2py/units.py) — Pint refuses to combine quantities from two
  registries.
- A worksheet name that collides with a Python keyword or builtin gets a `_` suffix (`range` →
  `range_`). `sanitize()` does it; the one exception is a **builtin call head**, which must reach the
  `FUNCTIONS` lookup literally (Mathcad's `if` is a Python keyword, and `max`/`min`/`sum` are builtins
  that `FUNCTIONS` already remaps).
- A **bare call region** — an `<ml:apply>` under `<math>` with no `<ml:define>` and no `<ml:eval>`, e.g.
  `Seed(1)` on its own line — is `ir.Statement` and emits a plain call. Mathcad shows no result for it,
  so printing would invent output. Inside a program body the same shape is `ir.ExprStmt`: Mathcad's
  implicit return is a block's *last* line only.
- A **builtin we know of but don't implement** goes in `mapping.UNIMPLEMENTED` (name -> why), which
  turns its region — and every later region that read what it defined — into a visible
  `# TODO unsupported region` comment. Without that the call emits as a bare name and the module dies
  on a `NameError` at import, taking the convertible rest of the sheet with it. The taint clears the
  moment a later region rebinds the name, and a worksheet that defines the name itself is untouched.
  The table is currently **empty** — every builtin the fixtures reach is implemented — but it stays the
  right home for the next one.
- Unknown/unsupported constructs emit a visible `# TODO unsupported: <note>` so output still
  loads — never silently drop a region. A suppressed **region** also carries the Python it would
  have been, commented out above its note (`ir.UnsupportedRegion.original` holds the region it
  replaced; the *backends* render it, so the parser never formats Python). Without that a reader sees
  `needs b, left undefined above` with no way to learn what `b` was, and the point of a visible TODO
  is that someone can act on it. An echo is built through `print_lines`, which lifts such a note
  onto its own line: `print(None  # TODO …)` would close its parenthesis *inside* the comment and stop
  the module parsing, which is the one outcome the convention exists to prevent.
- Header and footer regions are document context, not worksheet scope. `convert_worksheet` parses
  `header.xml` and `footer.xml` with their own relationship maps into `Worksheet.header` / `.footer`;
  both backends emit their text and math as comments by default (`--no-header-footer` excludes them).
  Header math — and *only* math — is labelled `[display math]` and never executes; a note or a plot
  gets no label, since `[display math] TODO unsupported: …` would claim the note was an equation.
  A dynamic page field is omitted paragraph by paragraph, through the regex `_field_pattern` builds
  from the `<pageNumber template=…>`: the same region can carry a project name beside the number.
  Both parses go through `_context_regions`, which catches **any** exception and leaves one
  `# TODO unsupported` note in its place: the context is decoration, and before it was parsed at all
  nothing a header held could stop a sheet converting.
- Mathcad's `≡` (`<ml:globalDefine>`) binds over the **whole** sheet, so `_hoist_global_defines` moves
  those regions to the top before every other pass. It's the one construct that breaks reading order.
- A region **Mathcad itself** couldn't compute (`result.xml` holds an `<engineError>` — `mode(v)` with
  no repeated value, `ln(0)`, a program branch that returns nothing) is translated faithfully and then
  wrapped in a `try`/`except` that prints Mathcad's own wording, so one such region can't abort the
  generated module. `ir.Region.cached_error` carries the message; see the `statistics.mcdx` schema note.
- Mathcad's `X[i] := …` splits two ways. A **bare range variable** as the index is a parallel build
  (`ir.IndexAssign` → one `index_build` pass, elements independent). Anything else — a constant
  (`data[2] :=`), an offset (`guess[i+1] :=`), or a matrix of such slots — is a **difference equation**
  (`ir.Recurrence`), which Mathcad evaluates *sequentially* and which emits a loop inside a `def` so its
  index stays local to the recurrence.
- `--no-prints` (opt-in, `.py` output only) renders every inline-evaluation echo as a
  `# = <expr>` comment instead of a `print(...)` call — `# shown in Mathcad` where the echo is
  just the name the line assigns, since the expression would repeat it. The script still
  computes; it shows nothing, so it is for *reading* a sheet, not for checking its numbers.
  A notebook has cell output of its own, so the flag is **refused** there rather than silently
  ignored. Two consequences fall out of existing conventions rather than needing new code: the
  import list is read off the emitted *code* (`_identifiers` tokenizes comments away), so a
  helper nothing but an echo used — `disp`, typically — correctly stops being imported; and a
  region whose only statement was that print leaves `guard_cached_error` with a comment for a
  body, where a `try` would be a `SyntaxError`, so the guard degrades to its note alone.

- `--trace-source` (opt-in, default off) annotates each generated statement with
  `# mcdx region <id>` — the originating `<region>`'s `region-id` in `worksheet.xml` — plus any
  renamed target's original Mathcad name (`# mcdx region 12, "σ_c" -> sigma_c`) and, if the region
  is tagged via Prime's Input/Output panel, its Application Automation alias from
  `mathcad/integration.xml` (`# mcdx region 0, input alias "x"`) — the literal name MathcadPy sets
  or reads the region by, which can differ from both the Mathcad and Python names (an un-named
  output defaults to e.g. `out`/`out_0`). This lets the `read-mathcad` skill trace a line of
  generated Python back to the source XML node (to edit it) or the name MathcadPy automation
  actually knows it by. `ir.Region.source` (an `ir.SourceRef`) is always populated during parsing
  regardless of the flag; only emission is gated. A `<spec-table>` column group shares one
  `region-id` (its per-column `resultRef` isn't captured). `integration.xml` is a sibling zip part
  to `worksheet.xml`, present (usually as a bare `<regions/>`) in every `.mcdx`.
- Add new builtins/units/constants to [mapping.py](mcad2py/mapping.py) (data, not code). A new
  **runtime helper** needs no *import* registration: the generated module's imports are read off the
  emitted text (every public name defined in [runtime.py](mcad2py/runtime.py) is a candidate), so
  writing the helper and mapping the Mathcad name to it is most of the job. Anything the text doesn't
  reference isn't imported — [tests/test_generated_imports.py](tests/test_generated_imports.py) pins
  both directions across every fixture. Two things it *does* need:
  - **Every argument can arrive as a Pint quantity**, so a bare `float(x)`, `int(x)`, `x.magnitude`
    or `np.<anything>(x)` on an incoming value is a bug — `float()` reads an *unreduced* dimensionless
    ratio's raw magnitude (`mm/mm` → not what Mathcad shows), and most NumPy entry points simply raise
    on a quantity (`np.real` has no Pint implementation at all). Go through the existing seam:
    `_split`/`_join` to take a value apart and put its unit back, `_reduce_dimensionless` (or the
    distribution family's `_num`/`_count`) for a parameter that must end up a plain number, and
    `.to(unit)` before comparing two values that each carry one. Binning `mm` edges against `m` data,
    or feeding `fsolve` a raw magnitude, produces a plausible wrong number rather than an error —
    which is the failure mode this seam exists to prevent.
  - An entry in [shapes.py](mcad2py/shapes.py)'s `_CALL_KINDS` if it **always** returns an array (see
    the `·` bullet below). Leave it out when the return shape follows the *argument's* shape (the
    `d`/`p`/`q` distribution wrappers) or depends on which overload was called (`histogram`) — a wrong
    kind is worse than `UNKNOWN`, which just declines to rewrite.
- Run [tools/strip_mcdx_metadata.py](tools/strip_mcdx_metadata.py) on any new fixture before
  committing: it removes the authoring metadata a `.mcdx` carries in parts you never see in Prime
  (`docProps/core.xml`'s `creator`/`lastModifiedBy`, `docProps/app.xml`'s `Company`, and the printed
  header/footer). It rewrites only those parts — `worksheet.xml` and `result.xml` stay
  **byte-identical**, so no cached value or test expectation moves. `--check` is the same scan as a
  report and is wired into CI so a later worksheet can't quietly reintroduce a name. A fixture whose
  header/footer *is* the thing under test would be gutted by that strip, so the tool takes
  `--keep-header-footer`, and names such worksheets in `_KEEP_HEADER_FOOTER` (currently just
  `header_footer.mcdx`) so the CI glob passes without an exemption flag. The exemption covers those two
  parts only — `docProps` is blanked as for any other sheet — so anything in an exempt header must be
  invented, never a real project or company.
- The **write path** is four tools, deliberately separate from the converter (which is read-only) and
  from each other; the zip/region surgery they share lives in
  [tools/_mcdx_edit.py](tools/_mcdx_edit.py). [tools/set_mcdx_value.py](tools/set_mcdx_value.py) sets one literal input by the
  `region-id` that `--trace-source` prints — pure zip surgery, no Mathcad needed, and it **refuses**
  anything that isn't a literal (a formula, matrix, range or function definition) rather than
  overwrite a sheet's math. It rewrites `worksheet.xml` only, and inside it only the one number.
  [tools/set_mcdx_literal.py](tools/set_mcdx_literal.py) takes the case it refuses — one `<ml:real>`
  *inside* a formula (the `1.5` in `f_cd := 30 MPa / 1.5`) — leaving the expression tree untouched.
  Its contract is built for an **agent**: numbers are addressed by their ordinal in the region,
  `--expect` is required so a stale ordinal fails loudly rather than writing a plausible wrong
  number, and the region is rendered back to Python before *and* after so the edit is verified
  before anything is written. Each number carries a **kind**; `exponent`, `index` and
  `display-scale` are gated behind `--allow-kind`, because they change what the formula *means*
  rather than what it is worth. Two things the fixtures taught it: Prime writes a negative straight
  into `<ml:real>` (no `<ml:neg/>` wrapper, unlike a top-level define), and it writes `.87` with a
  leading dot — so `format_number` passes that form through rather than normalising bytes for no gain.
  Either tool leaves `result.xml` **stale**, which is what [tools/recalc_mcdx.py](tools/recalc_mcdx.py)
  fixes: it drives Prime through MathcadPy's Application Automation to recompute and save. Prime's
  `Synchronize()` is **asynchronous** — saving straight after it writes back the *old* numbers — and
  "no `Pending` entry" alone is not a finish test, because an edited-but-unrecalculated sheet already
  reads fully `Synchronized`. The loop therefore waits for two consecutive byte-identical,
  `Pending`-free saves — not counting header/footer math, which Prime never computes and leaves
  `Pending` for good. MathcadPy is the `mathcad` extra, not a dependency: Windows-only, and it needs
  Prime installed. Prime is left running unless the tool launched it (`Dispatch` attaches to a running
  instance, and quitting it would close the user's other worksheets).
- Writing a whole **formula** back needs the reverse of the pipeline, and
  [emit/mcdx_backend.py](mcad2py/emit/mcdx_backend.py) is its first half (stage A): IR → `math50`
  XML, a backend like the other two. Its subset is a deliberate whitelist — numbers, units,
  `+ - * / **`, negation, names — and everything else raises `Unsupported`, because emitting a
  half-understood construct into a proprietary format is worse than refusing. It emits **prefixed
  text, not ElementTree**, so a write stays byte-minimal and nothing outside the replaced span is
  re-serialised; the price is that the output is only valid inside a worksheet binding `ml:`,
  which every `worksheet.xml` does on its root. Three things the fixtures settled: Prime has
  **two encodings for a subscripted name** (inline XAML, and plain text with an underscore) that
  the parser reads identically, so a rewrite reuses the sheet's own `<ml:id>` bytes via
  `harvest_ids()` instead of synthesising and silently restyling; `<ml:parens>` is cosmetic *except
  where Prime draws in line* — its rule is looser than Python's around a fraction or a superscript
  but **stricter** inside a `<ml:scale/>`, whose value slot needs a group for an inline product
  (`(0.85·30) MPa`), which Prime added itself when re-saving a sheet this backend wrote; and two constructs survive no whole-region
  rewrite — `<ml:percent/>` (parsed as `x / 100`, so `80%` re-emits as `80/100`) and the
  `split=`/`inline=` line-break hints. Re-emitting every `<ml:apply>` in every fixture reproduces
  Prime's own bytes for 1024 of 1124, and region 0 of `plain_concrete_cohesion.mcdx` round-trips
  the worksheet byte-identically. Two shapes needed a looser parens rule than Python's to reach
  that: Prime *draws* a scaled quantity as juxtaposition and a division as a stacked fraction, so
  neither needs a group — except a fraction under a power, where Prime writes one. The fraction's
  own numerator and denominator need none either: the bar is the group.
- Stage B closes the loop: [parser/python_expr.py](mcad2py/parser/python_expr.py) reads the
  generated Python back to IR with `ast`, and [tools/set_mcdx_formula.py](tools/set_mcdx_formula.py)
  replaces one region's formula with it. Three decisions carry it. **Names are not un-sanitized** —
  `sanitize()` has no inverse, so `symbol_table()` maps the *generated Python text* of every name in
  the sheet back to the node that produced it; a name the sheet never uses is refused, which is also
  the right answer, since inventing a Mathcad identifier is a separate job. **`reconcile()` keeps
  what the text cannot say** — Mathcad writes `30 MPa` as either `<ml:scale/>` or `<ml:mult/>` and an
  `.xmcd`-converted sheet labels names `*` rather than `VARIABLE`, so wherever the new node and the
  old one print the same Python the *sheet's* node wins, and an edit to one operand cannot restyle
  the rest. **The tool refuses any region it cannot reproduce byte for byte**: before touching
  anything it re-emits the formula already there and compares with Prime's bytes, which catches
  `<ml:percent/>`, the `split=` hints and an author's redundant bracket without enumerating them.
  It replaces the smallest subtree — inside `<ml:eval>`, past any wrapping `<ml:parens>` — so the
  target name, the unit override and the result format keep their own bytes, and it verifies by
  converting the whole edited sheet and comparing the region's expression before it writes.
  Printing every fixture expression and reading it back gives the identical IR for 1112 of 1113;
  writing a formula back unchanged is a byte no-op on 336 regions.
- `mcad2py build` ([build_mcdx.py](mcad2py/build_mcdx.py)) is the reverse converter, and it is
  experimental. It reads only the flat dialect `convert -f py` writes, and raises `Refused` for
  anything else. A change to what codegen prints is therefore a change to its input: `test_round_trip`
  in [tests/test_build_mcdx.py](tests/test_build_mcdx.py) converts, builds and converts every
  fixture again, and must give the same Python.
- Mathcad's `·` is scalar, matrix *and* dot product; [shapes.py](mcad2py/shapes.py) decides which by
  inferring shapes across the whole sheet, and only rewrites to `matmul` when **both** operands are
  provably arrays (never under a vectorize arrow). Give a new array-returning builtin an entry in its
  `_CALL_KINDS` table.

## Testing

Tests convert a `references/*.mcdx`, **execute** the generated Python, and assert that values match
Mathcad's cached `result.xml` (~14 sig figs). Prefer that execute-and-compare style when adding a sample.
[tests/conftest.py](tests/conftest.py) holds the shared pieces — `run_sheet` (convert + exec, capturing
each `print` argument as an *object*), `flat` (column-major magnitudes, matching the cache's order), and
`cached_results`/`result_refs` (read `result.xml` instead of transcribing it, which is what makes an
82-region catalogue sheet testable). It also sets the headless `Agg` backend once.

Per-test detail — which fixture pins which feature, and the documented divergences (stale caches, LAPACK
eigenvalue ordering, Pint's Julian year) — lives in [docs/test-coverage.md](docs/test-coverage.md); read
the entry for a test before changing it, and add one when you add a fixture.

**A green fixture doesn't mean the helper is right** — it means it's right for the one call the
worksheet happens to make. A fixture exercises a helper at whatever units, shapes and argument types
its author used, so anything the sheet didn't reach is untested: a helper called only on dimensionless
values, only on scalars, or only with both arguments already in the same unit. After the
execute-and-compare test passes, add a direct unit test for the arms the sheet skipped — the
dimensioned call, the array call, the two-values-in-different-units call. Both bugs found reviewing
`probability.mcdx` were of exactly this kind, and both were in helper code its 90 green echoes ran.

**Reference files are test fixtures — don't edit them.** Tests compare generated output against each
`.mcdx`'s cached `result.xml`; changing a worksheet (e.g. a `phi` value) silently shifts every
dependent cached number and breaks the hardcoded expected values.

The committed `references/*.py` and `*.ipynb` beside them are **generated artifacts**, and
[tests/test_reference_artifacts.py](tests/test_reference_artifacts.py) holds them to a fresh
conversion. A change to codegen is therefore expected to fail that test — regenerate the artifacts in
the same commit (`mcad2py convert references/<sheet>.mcdx [-f py]`) rather than adjusting the test.
Notebooks are the exception worth knowing: `nbformat` re-randomises every cell `id` on each run, so
regenerate one only when its *content* changed and patch the affected cell otherwise — the test
compares notebooks with ids stripped for exactly this reason.

## Not yet supported (next targets)

For a full **function-catalog coverage map** — every Mathcad function category vs. what we emit, plus a
prioritized TODO — see [docs/mathcad-function-coverage.md](docs/mathcad-function-coverage.md).

The **interpolation & prediction family is complete** — the three cubic splines with `interp`, the
polynomial set (`polyint`/`polyiter`/`polycoeff`), `rationalint`, `Thiele`/`Thielecoeff` and `predict`,
all exact against `references/interpolation_prediction.mcdx`. Three of them were only pinnable from the
cache: `polyiter` stops on the change between two successive interpolations (not on the error
estimate) taking points in the order given, `Thielecoeff` divides by **1e-65** rather than raising on a
zero reciprocal difference, and `predict` is Burg's maximum-entropy method. What's *not* done there is
`Spline2`'s **adaptive knot placement**. (The outlier family that sits beside it in the same worksheet
— `Grubbs`/`GrubbsClassic`/`ThreeSigma`/`trim` — is done and exact, against both PTC's published
example matrices and `references/grubbs.mcdx`. The published pages pin the `1 - a` confidence
convention and the *population* standard deviation; the sheet pins the two readings no page shows —
**no call ever returns an empty table** (with nothing past the bound the closest point comes back)
and a **matrix argument is one flat bag** whose position is a nested `(row, col)` column. See the
schema note.)
Everything there **except the knot placement** is solved and implemented exactly — the packed vector
layout, `Binterp` (a clamped B-spline returning value + three derivatives), the weighted least-squares
fit (`w` is a *standard deviation*, so the weight is `1/w²`), the drop-data-outside-the-knot-range
rule, and `DWS` — see the schema note and
[tests/test_least_squares_spline.py](tests/test_least_squares_spline.py). `Spline2` **raises** when it
would have to place its own knots, and is therefore gated **per call, not per name** — it is *not* in
`mapping.UNIMPLEMENTED`; `regions._spline2_needs_its_own_knots` decides. A call converts when the
knot vector is provable: five arguments (the last is positionally the knot slot), a literal ascending
vector, or a name the same sheet already passed in that fifth slot. A scalar in the knot slot is
`level`, an unsorted literal is weights, and anything computed cannot be told apart before the sheet
runs — all of those are suppressed, because emitting them would put a `NotImplementedError` at import
time. `Binterp` and `DWS` need no gate at all: both only read a packed vector, so they follow whatever
their `Spline2` did, and the ordinary taint carries a suppressed one downstream. The knot-count loop
itself is solved bar one step — see the schema note.

`find` solve blocks and `lsolve` work; `minerr`/`maximize`/`minimize`/`root`/`polyroots` don't yet.
`solve_block` (runtime) falls back
to a bounded random-restart search when `fsolve` reports success without actually reducing the
residual (a locally-flat/degenerate Jacobian, seen on `references/biaxial_bending.mcdx`'s double
integral) — capped at one retry so a bad case costs a few minutes, not tens; it prints a warning and
returns its best candidate if that still doesn't confirm convergence, rather than silently returning a
wrong answer.
The **statistics family is complete** (descriptive, regression, and the Numerical Recipes correlation
set — see `references/statistics.mcdx`), and so is the **probability distribution family**: `norm`, `t`,
`weibull`, `unif`, `exp`, `gamma`, `beta`, `F`, `chisq`, `lnorm`, `logis`, `cauchy`, `geom`, `hypergeom`,
`binom`, `nbinom` and `pois` all have their `d`/`p`/`q`/`r` sets (a four-line `scipy.stats` wrap each),
plus the Mathcad-15 `cnorm` alias (`pnorm(x, 0, 1)`) — see `references/probability.mcdx`. Only a few
out-of-scope niche families (finance-adjacent) remain unmapped.
**The random number family reproduces Mathcad's stream exactly**, all but two of it. Prime's generator
is the Microsoft C runtime `rand()`; `Seed` is `srand`, and it **returns the previous 32-bit state**
(not the seed, not a status code — running the LCG backwards from that echo is a useful debugging
tool). `runif` packs two `rand()` calls into 30 bits; `rnorm` is Kinderman-Monahan ratio of uniforms
with the exact `sqrt(8/e)` constant; the continuous families are inverse CDFs on `u` (never `1 - u`);
`rpois` is Knuth multiplication; `rgamma`/`rchisq`/`rbeta`/`rF`/`rnbinom` are all built on one gamma
whose shape Prime splits into exponentials, a squared normal for a half, and Johnk's ratio for any
other fraction. Every one of those is byte-exact against `references/seed.mcdx`'s cache (0.0 error,
including its 1000-element sample) and deliberately does *not* use NumPy — see the `seed.mcdx` schema
note for the per-function table.
Two remain on NumPy: **`rt`** (its value is exactly `z1/z2`, six uniforms, but the cached block
consumed seven — the extra one is unexplained and guessing would silently negate half the draws) and
**`rhypergeom`** (its only cached call is degenerate). `Seed` reseeds NumPy as well, so both stay
repeatable run-to-run without being Mathcad's numbers, and a sheet calling either desynchronises the
stream for everything after it. To crack one, use the trick the schema note records: seed, draw *one*
value, then `runif(4,0,1)` — where the stream resumes tells you how many uniforms the draw consumed,
which identifies the method. Mathcad applies any of these
**element-wise to a vector with no vectorize arrow** (`dweibull(x, s)` over a column of measurements is
an ordinary worksheet line), so a `d`/`p`/`q` helper returns SciPy's own result and must never wrap it
in `float()` — that raises on exactly the array call. Two things there are not byte-reproducible:
anything downstream of an `rt` or `rhypergeom` draw (including a Monte Carlo simulation's derived
`Prob` and a random sample's histogram bin edges), and the four NR p-values, which
use a Chebyshev `erfcc` we deliberately don't reproduce (SciPy's exact `erfc` is the better number; they
agree to ~1e-7).
**Difference equations** (seeded iteration) are supported in all three shapes — scalar, a simultaneous
system, and a matrix recurrence writing two-subscript slots (`references/difference_eq.mcdx`). Not
covered: a *self-referential* bare-index form (`X[i] := f(X[i-1])` with no offset on the target), which
still takes the parallel `index_build` path and would read a stale element.
Multi-line **imperative programs** (loops, local `←` assigns, `return`, `tryCatch`, program-built
vectors) are now supported (`ir.ProgramBlock` → a Python `def`; `X[i] :=` → `vec_set`); a single-arg
branching/clamp function is wrapped `elementwise` so the vectorize arrow applies it per element (see the
RC_col schema notes). Square roots now emit `nth_root(x, n)` (a *dimensioned* radicand keeps its unit; a
dimensionless one reduces first). Parametric xy plots (both axes are data vectors, e.g. a section
outline) now render correctly — a sampling domain is only inferred when an axis is a bare *range* (see
the schema note) — and an xy plot whose variable is never *defined* gets Mathcad's invented -10..10
domain (also a schema note). The **trig and hyperbolic families are complete** (including `sec`/`csc`/`sinc`,
`atan2`/`angle`, and all six inverse hyperbolics), with `acot`'s Maple/MuPAD `(0, π)` branch confirmed
against a cached negative argument (see the schema note). The **vector & matrix family is complete**,
the **table searches** (`match`/`lookup`/`vlookup`/`hlookup`/`vhlookup`) included — and with it come the
two-subscript read/write forms and the `·`-disambiguating shape pass. Two things there are *not*
byte-reproducible and shouldn't be treated as bugs: LAPACK's **eigenvalue ordering** differs from
Mathcad's for nonsymmetric matrices and for `genvals` (the multisets agree), and **eigenvector signs**
are arbitrary in any implementation.
`TOL`/`CTOL` from `calculation.xml` aren't consumed yet (solve uses fsolve defaults).
Scriptable-control JScript is **intentionally** not transpiled — we surface the control's cached
output value (the `RL` attribute) instead, which is faithful as long as the worksheet was last saved
with the desired selection. A control with no cached `RL` falls back to a `# TODO unsupported` region.

Nice-to-have: an opt-in `--externalize-images` (or `--media-dir`) flag that writes picture
regions as sidecar files next to the output notebook and references them with a relative link,
instead of the default self-contained base64 embed. Only meaningful for file output (not `-o -`
stdout); keep embedding as the default since it stays portable. Wanted mainly to keep git diffs
clean when generated notebooks are committed.

Nice-to-have: a **write path** into `mathcad/integration.xml` to tag a region as an Input/Output for
MathcadPy automation when the sheet's author never used Prime's Input/Output panel — i.e. `--trace-source`
reads these tags (see the Conventions bullet above), this would let Claude *add* one. Mechanically cheap:
append `<region region-id="N" ioTagType="Input"><inputAliases><alias>NAME</alias></inputAliases></region>`
to the part's `<regions>` (`Output`/`outputAliases` for the other direction) and rezip — confirmed via
`references/io.mcdx` that `integration.xml` carries no checksum and isn't even referenced via an OPC
relationship (Prime finds it by well-known path), so no other part needs to change. Two things a tool
should check before writing: the target region should be a plain literal `ir.Define` (a formula region
tagged Input would have automation overwrite the formula, not a value) and the new alias shouldn't collide
with an existing one in the file. Unverified: whether Prime's automation engine honors a hand-inserted tag
it didn't write itself, and whether it survives a later human re-save in Prime — no access to Prime/MathcadPy
here to confirm round-trip fidelity. Shape: a small `tools/tag_mcdx_input.py` (mirroring
`strip_mcdx_metadata.py`) doing the write, plus a skill layer that knows when to reach for it and applies
the two checks above — not folded into the converter itself, since this is a write path into a proprietary
format rather than `--trace-source`'s read-only annotation.

## Scope

Prime `.mcdx` only (`worksheet50`/`math50`). Legacy `.xmcd` (Mathcad 15, `math30`) is a future
front-end — add it as a new parser producing the same IR.
