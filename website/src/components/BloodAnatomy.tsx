import {useId, useRef, useState, type CSSProperties, type ReactNode} from 'react';
import clsx from 'clsx';
import Translate, {translate} from '@docusaurus/Translate';
import {useSeen} from '@site/src/lib/motion';
import {OutArrow} from './BloodPrimitives';
import {InkTabs} from './InkTabs';
import styles from './BloodAnatomy.module.css';

type TabId = 'effects' | 'mmap' | 'manifest';

type AnnotatedLine = {
  code: string;
  mark?: string;
  cut?: 1 | 2 | 3 | 4;
  note?: string;
};

type AnatomyTab = {
  id: TabId;
  label: string;
  sourcePath: string;
  githubUrl: string;
  caption: string;
  lines: readonly AnnotatedLine[];
};

function getAnatomyTabs(): readonly AnatomyTab[] {
  return [
    {
      id: 'effects',
      label: translate({
        id: 'bloodAnatomy.tab.effects',
        message: 'Typed effects',
        description: 'Tab label for typed effects exhibit in BloodAnatomy',
      }),
      sourcePath: 'src/main.blood',
      githubUrl: 'https://github.com/Zozi96/spoor/blob/main/src/main.blood',
      caption: translate({
        id: 'bloodAnatomy.effects.caption',
        message: 'Capabilities live in function signatures; live OS services swap cleanly via provide.',
        description: 'Caption for typed effects exhibit in BloodAnatomy',
      }),
      lines: [
        {
          code: 'pub fn main() -> u8 needs { std.sys.Host } {',
          mark: 'needs { std.sys.Host }',
          cut: 1,
          note: translate({
            id: 'bloodAnatomy.effects.note1',
            message: 'host capabilities declared in signature',
            description: 'Footnote 1 in typed effects exhibit',
          }),
        },
        {code: '    let args: Vec<str> = std.os.args()'},
        {code: '    if cmd == "search" {'},
        {
          code: '        provide { std.os.Libc, daemon.SockTimeoutSys } {',
          mark: 'provide',
          cut: 2,
          note: translate({
            id: 'bloodAnatomy.effects.note2',
            message: 'swap live OS services for test doubles',
            description: 'Footnote 2 in typed effects exhibit',
          }),
        },
        {
          code: '            provide { std.tasks.PoolTasks } {',
          note: translate({
            id: 'bloodAnatomy.effects.note3',
            message: 'parallel verification on Blood task pool',
            description: 'Footnote 3 in typed effects exhibit',
          }),
        },
        {code: '                return cli.search(rest, VERSION)'},
        {code: '            }'},
        {code: '        }'},
        {code: '    }'},
        {code: '}'},
      ],
    },
    {
      id: 'mmap',
      label: translate({
        id: 'bloodAnatomy.tab.mmap',
        message: 'mmap segment',
        description: 'Tab label for mmap segment exhibit in BloodAnatomy',
      }),
      sourcePath: 'src/index/format.blood',
      githubUrl: 'https://github.com/Zozi96/spoor/blob/main/src/index/format.blood',
      caption: translate({
        id: 'bloodAnatomy.mmap.caption',
        message: 'Value structs and compile-time derives map directly over base.bgi postings with zero GC.',
        description: 'Caption for mmap segment exhibit in BloodAnatomy',
      }),
      lines: [
        {code: 'namespace spoor.index'},
        {code: ''},
        {
          code: 'priv const BASE_MAGIC: [u8] = b"BGIDX002"',
          mark: 'b"BGIDX002"',
          cut: 3,
          note: translate({
            id: 'bloodAnatomy.mmap.note1',
            message: 'immutable base.bgi header magic',
            description: 'Footnote 1 in mmap segment exhibit',
          }),
        },
        {code: 'priv const BASE_TRAILER: [u8] = b"BGIEND02"'},
        {code: 'priv const FORMAT_VERSION: u32 = 2u32'},
        {code: ''},
        {
          code: '@derive(Copy)',
          mark: '@derive(Copy)',
          cut: 4,
          note: translate({
            id: 'bloodAnatomy.mmap.note2',
            message: 'compile-time derive, zero heap alloc',
            description: 'Footnote 2 in mmap segment exhibit',
          }),
        },
        {code: 'pub struct PostingRef {'},
        {
          code: '    pub doc_freq: u32,',
          note: translate({
            id: 'bloodAnatomy.mmap.note3',
            message: 'direct O(1) slice into mmap postings',
            description: 'Footnote 3 in mmap segment exhibit',
          }),
        },
        {code: '    pub is_bitset: bool,'},
        {code: '    pub off: u64,'},
        {code: '    pub byte_len: u64,'},
        {code: '}'},
      ],
    },
    {
      id: 'manifest',
      label: translate({
        id: 'bloodAnatomy.tab.manifest',
        message: 'Zero C or Rust',
        description: 'Tab label for package manifest exhibit in BloodAnatomy',
      }),
      sourcePath: 'package.blood',
      githubUrl: 'https://github.com/Zozi96/spoor/blob/main/package.blood',
      caption: translate({
        id: 'bloodAnatomy.manifest.caption',
        message: 'Every dependency — regex, directory walk, and filesystem watch — is a pinned Blood package.',
        description: 'Caption for package manifest exhibit in BloodAnatomy',
      }),
      lines: [
        {code: 'Package {'},
        {code: '    name: "spoor"'},
        {code: '    entry: "spoor.main"'},
        {code: '    ffi: Ffi { symbols: ["mallopt", "setsockopt"] }'},
        {code: '    deps: ['},
        {
          code: '        Dep { name: "regex", source: .Blood },',
          mark: '.Blood',
          cut: 1,
          note: translate({
            id: 'bloodAnatomy.manifest.note1',
            message: 'linear-time regex, native Blood pkg',
            description: 'Footnote 1 in package manifest exhibit',
          }),
        },
        {
          code: '        Dep { name: "walk",  source: .Blood, caps: [.Env, .Fs], allow_ffi: true },',
          mark: 'caps: [.Env, .Fs]',
          cut: 2,
          note: translate({
            id: 'bloodAnatomy.manifest.note2',
            message: 'capability-gated directory walker',
            description: 'Footnote 2 in package manifest exhibit',
          }),
        },
        {
          code: '        Dep { name: "watch", source: .Blood, caps: [.Clock, .Env, .Fs], allow_ffi: true }',
          note: translate({
            id: 'bloodAnatomy.manifest.note3',
            message: 'live watch drain on query',
            description: 'Footnote 3 in package manifest exhibit',
          }),
        },
        {code: '    ]'},
        {code: '}'},
      ],
    },
  ];
}

const BLOOD_KEYWORDS = new Set([
  'namespace',
  'pub',
  'priv',
  'fn',
  'struct',
  'enum',
  'const',
  'type',
  'where',
  'test',
  'let',
  'if',
  'else',
  'match',
  'return',
  'needs',
  'fails',
  'provide',
  'true',
  'false',
]);

const BLOOD_SCALARS = new Set([
  'u8',
  'u16',
  'u32',
  'u64',
  'i8',
  'i16',
  'i32',
  'i64',
  'f32',
  'f64',
  'bool',
  'str',
]);

const TOKEN_RE =
  /(b?"(?:\\.|[^"\\])*")|(@[a-z_][a-z0-9_]*)|(\b(?:0x[0-9a-fA-F_]+|\d[\d_]*(?:[ui](?:8|16|32|64)|f32|f64)?)\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)|(->|=>|::|[{}()[\];,.:=])|(\s+|.)/g;

function highlightBloodSnippet(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let idx = 0;
  TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = TOKEN_RE.exec(text)) !== null) {
    const [full, strTok, attrTok, numTok, wordTok, punctTok] = match;
    if (strTok) {
      out.push(
        <span key={idx++} className={styles.tkStr}>
          {full}
        </span>,
      );
    } else if (attrTok) {
      out.push(
        <span key={idx++} className={styles.tkFn}>
          {full}
        </span>,
      );
    } else if (numTok) {
      out.push(
        <span key={idx++} className={styles.tkStr}>
          {full}
        </span>,
      );
    } else if (wordTok) {
      if (BLOOD_KEYWORDS.has(wordTok)) {
        out.push(
          <span key={idx++} className={styles.tkKw}>
            {full}
          </span>,
        );
      } else if (BLOOD_SCALARS.has(wordTok) || /^[A-Z]/.test(wordTok)) {
        out.push(
          <span key={idx++} className={styles.tkType}>
            {full}
          </span>,
        );
      } else {
        const nextChar = text[TOKEN_RE.lastIndex];
        if (nextChar === '(') {
          out.push(
            <span key={idx++} className={styles.tkFn}>
              {full}
            </span>,
          );
        } else {
          out.push(full);
        }
      }
    } else if (punctTok) {
      out.push(
        <span key={idx++} className={styles.tkPunct}>
          {full}
        </span>,
      );
    } else {
      out.push(full);
    }
  }
  return out;
}

function renderCodeWithMark(line: AnnotatedLine): ReactNode {
  if (!line.code) return '\u00a0';
  if (!line.mark) return highlightBloodSnippet(line.code);
  const at = line.code.indexOf(line.mark);
  if (at < 0) return highlightBloodSnippet(line.code);
  const before = line.code.slice(0, at);
  const after = line.code.slice(at + line.mark.length);
  return (
    <>
      {before ? highlightBloodSnippet(before) : null}
      <mark className={styles.codeMark} data-cut={line.cut ?? 1}>
        {line.mark}
      </mark>
      {after ? highlightBloodSnippet(after) : null}
    </>
  );
}

export function BloodAnatomy({className}: {className?: string}) {
  const baseId = useId();
  const [active, setActive] = useState<TabId>('effects');
  const cardRef = useRef<HTMLDivElement>(null);
  const seen = useSeen(cardRef);

  const anatomyTabs = getAnatomyTabs();
  const currentTab =
    anatomyTabs.find((t) => t.id === active) ?? anatomyTabs[0]!;

  let noteCounter = 0;
  const annotatedLines = currentTab.lines.map((line) => {
    if (!line.note) return {...line, noteNum: undefined};
    noteCounter += 1;
    return {...line, noteNum: noteCounter};
  });
  const footnotes = annotatedLines.filter((l) => l.note && l.noteNum);

  return (
    <div
      ref={cardRef}
      className={clsx(styles.card, className)}
      data-seen={seen ? '' : undefined}>
      <div className={styles.head}>
        <InkTabs
          tabs={anatomyTabs}
          active={active}
          onChange={setActive}
          label={translate({
            id: 'bloodAnatomy.tablist.aria',
            message: 'Blood source code exhibits',
            description: 'ARIA label for BloodAnatomy tablist',
          })}
          idBase={baseId}
        />
        <span className={styles.fileTag}>{currentTab.sourcePath}</span>
      </div>

      <div
        role="tabpanel"
        id={`${baseId}-panel-${currentTab.id}`}
        aria-labelledby={`${baseId}-tab-${currentTab.id}`}
        tabIndex={0}
        className={styles.stage}>
        <p className={styles.caption}>{currentTab.caption}</p>

        <pre key={currentTab.id} className={styles.codeBlock}>
          {annotatedLines.map((line, i) => (
            <span
              key={i}
              className={styles.row}
              style={{'--i': i} as CSSProperties}>
              <code className={styles.code}>
                {renderCodeWithMark(line)}
                {line.noteNum ? (
                  <sup className={styles.sup} aria-hidden="true">
                    {line.noteNum}
                  </sup>
                ) : null}
              </code>
              {line.note ? (
                <i className={styles.note}>{line.note}</i>
              ) : null}
            </span>
          ))}
        </pre>

        {footnotes.length > 0 ? (
          <ol className={styles.footnotes}>
            {footnotes.map((item) => (
              <li key={item.noteNum} className={styles.footnoteItem}>
                <span className={styles.footnoteNum}>{item.noteNum}</span>
                <span>{item.note}</span>
              </li>
            ))}
          </ol>
        ) : null}
      </div>

      <div className={styles.foot}>
        <span>
          <Translate
            id="bloodAnatomy.footer"
            description="Footer note inside BloodAnatomy component">
            Blood (pre-alpha), no garbage collector, no custom C or Rust files
          </Translate>
        </span>
        <a
          className={styles.sourceLink}
          href={currentTab.githubUrl}
          target="_blank"
          rel="noopener noreferrer">
          <Translate
            id="bloodAnatomy.viewFile"
            description="Link label to open source file on GitHub">
            View file
          </Translate>
          <OutArrow />
        </a>
      </div>
    </div>
  );
}
