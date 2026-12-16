/** Static help / schema text for the `af` CLI. */

export interface CliCommandDoc {
  name: string;
  usage: string;
  summary: string;
}

/** Commands exposed by the core CLI (flow.* are added by the flow extension). */
export const CORE_COMMAND_DOCS: CliCommandDoc[] = [
  { name: 'system.ping', usage: 'af ping', summary: 'Ping the daemon' },
  { name: 'system.doctor', usage: 'af doctor', summary: 'Check Node, AutoIt, data dir, config and daemon health' },
  { name: 'system.stop', usage: 'af stop | af daemon stop', summary: 'Stop the daemon and cancel waiting commands' },
  { name: 'config.get', usage: 'af config get', summary: 'Print the current config' },
  { name: 'config.set', usage: 'af config set <key> <jsonValue>', summary: 'Validate and save a dotted config key (e.g. permissions.l2Allowlist)' },
  { name: 'window.list', usage: 'af window list [--visible]', summary: 'List top-level windows' },
  { name: 'window.info', usage: 'af window info --hwnd <h> | --process <name> | --title <regex> [--class ...] [--index N]', summary: 'Describe one window' },
  { name: 'window.activate', usage: 'af window activate <selector>', summary: 'Bring a window to the foreground' },
  { name: 'window.close', usage: 'af window close <selector> [--force]', summary: 'Close a window' },
  { name: 'window.show', usage: 'af window maximize|minimize|restore <selector>', summary: 'Change window state' },
  { name: 'window.move', usage: 'af window move <selector> --x N --y N --width N --height N', summary: 'Move/resize a window' },
  { name: 'window.tree', usage: 'af window tree <selector> [--depth N] [--max-nodes N]', summary: 'Get the Win32 control tree' },
  { name: 'process.list', usage: 'af process list [--name <name>]', summary: 'List processes' },
  { name: 'process.start', usage: 'af process start <path|uri> [args...] [--cwd <dir>] [--shell]', summary: 'Start a process/URI (allowed by permissions.l2Allowlist, else NEEDS_APPROVAL)' },
  { name: 'process.kill', usage: 'af process kill --pid <n> | --name <name>', summary: 'Kill a process (allowed by permissions.l2Allowlist, else NEEDS_APPROVAL)' },
  { name: 'screen.shot', usage: 'af screen shot [--hwnd <h> | <selector>] [--rect x,y,w,h] [--monitor N] [-o <file>]', summary: 'Capture a PNG screenshot' },
  { name: 'screen.info', usage: 'af screen info', summary: 'List monitors' },
  { name: 'cursor.position', usage: 'af cursor position', summary: 'Get cursor position' },
  { name: 'input.click', usage: 'af click --x N --y N [--button left|right|middle] [--double] [--mods ctrl,shift] [<selector>]', summary: 'Click at screen coordinates (optional window activation first)' },
  { name: 'input.move', usage: 'af move --x N --y N [--duration ms]', summary: 'Move the mouse' },
  { name: 'input.drag', usage: 'af drag --from x,y --to x,y [--duration ms] [--steps N] [--button left|right]', summary: 'Drag between two points' },
  { name: 'input.key', usage: 'af key <keys> [<selector>]', summary: 'Send key/chord, e.g. "ctrl+s"' },
  { name: 'input.type', usage: 'af type <text> | af type --text <text> [--delay ms] [<selector>]', summary: 'Type text' },
  { name: 'input.settext', usage: 'af set-text --text <text> [<selector>] [--control-id N | --class <c> --control-text <t>]', summary: 'Set text via control or clipboard paste (ctrl+v)' },
  { name: 'clipboard.get', usage: 'af clipboard get', summary: 'Read clipboard text' },
  { name: 'clipboard.set', usage: 'af clipboard set <text>', summary: 'Write clipboard text' },
  { name: 'wait.for', usage: 'af wait for <window|process|process-exit|file> [--process|--window-process <name>] [--title <regex>] [--class <c>] [--hwnd <h>] [--name <n>] [--pid <n>] [--path <p>] [--timeout ms] [--interval ms]', summary: 'Wait until a condition is met' },
  { name: 'observe', usage: 'af observe [<selector>] [--screenshot] [--with-tree] [--with-uia] [--with-ocr] [--with-detect] [--detect-desc <text>] [--depth N] [--max-nodes N] [--output <png>]', summary: 'Observation snapshot (window, optional tree/screenshot)' },
  { name: 'image.info', usage: 'af image info <png>', summary: 'Read PNG image dimensions' },
  { name: 'image.color.sample', usage: 'af image color sample <png> [--x N --y N | --center | --mode average|dominant|point] [--rect x,y,w,h]', summary: 'Sample a pixel/region color from a PNG image' },
  { name: 'image.color.find', usage: 'af image color find <png> --color <hex> [--tolerance N] [--occurrence N] [--rect x,y,w,h] [--origin x,y]', summary: 'Find a color region in a PNG (largest first) and get click coordinates' },
  { name: 'ocr.read', usage: 'af ocr read [<png>] [--lang L] [--rect x,y,w,h | <selector>] [-o <png>]', summary: 'OCR text from a PNG or a fresh screen/window capture (Windows OCR)' },
  { name: 'ocr.find', usage: 'af ocr find <text> [--image <png>] [--origin x,y] [--regex] [--occurrence N] [--lang L] [--rect x,y,w,h | <selector>]', summary: 'Find OCR text and return its image/screen click coordinates' },
  { name: 'detect.all', usage: 'af detect all [<selector>]', summary: 'YOLO detection (OBSERVE_UNAVAILABLE in this build)' },
  { name: 'detect.desc', usage: 'af detect desc <text> [<selector>]', summary: 'YOLO open-vocabulary detection (OBSERVE_UNAVAILABLE in this build)' },
  { name: 'trace.list', usage: 'af trace list [--limit N]', summary: 'List recent trace entries' },
  { name: 'trace.show', usage: 'af trace show <traceId>', summary: 'Show trace entries for a traceId (across days)' },
  { name: 'trace.export', usage: 'af trace export <traceId> [-o <file>]', summary: 'Export a trace as JSON' },
];

export const CLI_USAGE_LINES: string[] = [
  'AutoIt Flow CLI (af) — every command prints one JSON Envelope to stdout; diagnostics go to stderr.',
  '',
  'Usage: af [--json] [--timeout <ms>] <group> <command> [options]',
  '',
  'Global:',
  '  --json            Accepted and ignored (JSON is always the output format).',
  '  --timeout <ms>    Default timeout for waiting commands (also used for HTTP request timeout).',
  '  --help, -h        Show this help.  --version, -v  Show version.',
  '',
  'Common window selector flags (for window.*, click/key/type/set-text, observe):',
  '  --hwnd <n|hex>  --process <name>  --title <regex>  --class <class>  --index <0-based>',
  '',
  'Commands:',
  '  af doctor',
  '  af ping',
  '  af stop                    (== af daemon stop; sends system.stop)',
  '  af daemon start|stop|status|logs [--lines N]',
  '  af config get | af config set <key> <jsonValue>',
  '  af window list [--visible] | info | activate | close [--force] | maximize | minimize | restore | tree',
  '  af window move --x N --y N --width N --height N <selector>',
  '  af screen shot [--hwnd <h>] [--rect x,y,w,h] [--monitor N] [-o file] | af screen info',
  '  af image info <png> | af image color sample <png> [--x N --y N | --center] [--mode point|center|average|dominant] [--rect x,y,w,h]',
  '  af image color find <png> --color <hex> [--tolerance N] [--occurrence N] [--rect x,y,w,h] [--origin x,y]',
  '  af ocr read [<png>] [--lang L] [--rect x,y,w,h | <selector>] [-o file] | af ocr find <text> [--image <png>] [--origin x,y] [--regex] [--occurrence N]',
  '  af cursor position',
  '  af process list [--name n] | af process start <path|uri> [args...] | af process kill (--pid n | --name n)',
  '  af click --x N --y N [--button left|right|middle] [--double] [--mods ctrl,shift] [<selector>]',
  '  af move --x N --y N [--duration ms]',
  '  af drag --from x,y --to x,y [--duration ms] [--steps N] [--button left|right] [--mods ...]',
  '  af key <keys> [<selector>]',
  '  af type <text> | af type --text <text> [--delay ms] [<selector>]',
  '  af set-text --text <text> [<selector>] [--control-id N | --class c --control-text t]',
  '  af clipboard get | af clipboard set <text>',
  '  af wait for <window|process|process-exit|file> [--process <name> | --window-process <name> | --title <regex> | --path <p> | --name <n> | --pid <n>] [--timeout ms] [--interval ms]',
  '  af observe [<selector>] [--screenshot] [--with-tree] [--with-uia] [--with-ocr] [--with-detect] [--detect-desc <text>]',
  '  af trace list [--limit N] | af trace show <traceId> | af trace export <traceId> [-o file]',
  '  af flow list|show|validate|save|import|export|delete|new|run ...   (provided by the flow extension)',
  '  af schema --json           List daemon commands and CLI usage as JSON.',
  '  af help                    Show this help.',
  '',
  'Exit codes: 0 ok, 1 internal/executor, 2 usage, 3 needs approval, 4 timeout, 5 not found, 6 not unique, 7 stopped, 8 daemon/observe unavailable.',
];

export function helpText(): string {
  return CLI_USAGE_LINES.join('\n') + '\n';
}

export interface SchemaDoc {
  name: string;
  description: string;
  version: string;
  cli: {
    usage: string;
    globalFlags: Array<{ name: string; description: string }>;
    exitCodes: Record<string, string>;
  };
  commands: Array<{ command: string; usage: string; summary: string }>;
}

export function buildSchema(version: string, liveCommands?: Array<{ name: string; summary: string }>): SchemaDoc {
  const byName = new Map<string, { summary: string; usage: string }>();
  for (const d of CORE_COMMAND_DOCS) byName.set(d.name, { summary: d.summary, usage: d.usage });
  // Include live daemon commands (e.g. flow.*) that are not in the static list.
  for (const c of liveCommands ?? []) {
    if (!byName.has(c.name)) {
      byName.set(c.name, { summary: c.summary, usage: `af ${c.name.replace(/\./g, ' ')} ... (see af help)` });
    }
  }
  return {
    name: 'autoit-flow',
    description: 'Structured Windows desktop automation for AI agents',
    version,
    cli: {
      usage: 'af [--json] [--timeout <ms>] <group> <command> [options]',
      globalFlags: [
        { name: '--json', description: 'Accepted and ignored; output is always one JSON Envelope.' },
        { name: '--timeout <ms>', description: 'Default timeout for waiting commands.' },
        { name: '--help, -h', description: 'Show help text.' },
        { name: '--version, -v', description: 'Show version.' },
      ],
      exitCodes: {
        '0': 'success',
        '1': 'internal/executor/flow-invalid error',
        '2': 'usage error',
        '3': 'needs approval (L2 allowlist)',
        '4': 'timeout',
        '5': 'target/flow/trace not found',
        '6': 'target not unique',
        '7': 'stopped',
        '8': 'daemon unavailable / observe unavailable',
      },
    },
    commands: [...byName.entries()].map(([command, d]) => ({ command, usage: d.usage, summary: d.summary })),
  };
}
