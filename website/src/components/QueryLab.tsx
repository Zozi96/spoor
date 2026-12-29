import {
  useId,
  useMemo,
  useState,
  type CSSProperties,
  type ChangeEvent,
  type ReactNode,
} from 'react';
import clsx from 'clsx';
import Translate, {translate} from '@docusaurus/Translate';
import {play} from '@site/src/lib/sound';
import {FILES, FILE_COUNT, filesWith, look} from '@site/src/lib/tinyIndex';
import {InkTabs, type InkTab} from './InkTabs';
import {Lab} from './Lab';
import {Rolling} from './Rolling';
import styles from './QueryLab.module.css';

type Preset = 'rare' | 'common' | 'short';

function getPresets(): readonly InkTab<Preset>[] {
  return [
    {
      id: 'rare',
      label: translate({
        id: 'queryLab.preset.rare',
        message: 'Rare name',
        description: 'Tab label for rare identifier preset in QueryLab',
      }),
    },
    {
      id: 'common',
      label: translate({
        id: 'queryLab.preset.common',
        message: 'Common word',
        description: 'Tab label for common word preset in QueryLab',
      }),
    },
    {
      id: 'short',
      label: translate({
        id: 'queryLab.preset.short',
        message: 'Too short',
        description: 'Tab label for too-short query preset in QueryLab',
      }),
    },
  ];
}
const QUERIES: Record<Preset, string> = {
  rare: 'refund_handler',
  common: 'handler',
  short: 'id',
};

const COLS = 34;
const SHOWN = 4;

/** One stroke per file, leaning a little, like the grass of the home page. */
const STROKES = FILES.map((_, i) => {
  const x = (i % COLS) * 20 + 14 + ((i * 7) % 5);
  const y = Math.floor(i / COLS) * 24 + 8;
  return `M${x} ${y + 15}l${((i * 13) % 7) - 3}-15`;
});

function Line({text, query, hit}: {text: string; query: string; hit: boolean}): ReactNode {
  const at = hit ? text.indexOf(query) : -1;
  if (at < 0) return text;
  return (
    <>
      {text.slice(0, at)}
      <mark>{query}</mark>
      {text.slice(at + query.length)}
    </>
  );
}

/** Type a query and watch an index rule files out, and reading settle the rest. */
export function QueryLab(): ReactNode {
  const idBase = useId();
  const [preset, setPreset] = useState<Preset>('rare');
  const [query, setQuery] = useState(QUERIES.rare);
  const [held, setHeld] = useState<string>();
  const {pieces, nominated, verified} = useMemo(() => look(query), [query]);
  const withHeld = held && pieces.includes(held) ? filesWith(held) : undefined;

  const choose = (next: Preset) => {
    setPreset(next);
    setQuery(QUERIES[next]);
    setHeld(undefined);
  };

  const type = (e: ChangeEvent<HTMLInputElement>) => {
    const next = e.currentTarget.value;
    play('scratch');
    // The knock is for a name that has just been found, not for every letter.
    if (verified.size === 0 && look(next).verified.size > 0) play('found', {at: 0.05});
    setQuery(next);
  };

  // What matched first, then what only looked like it.
  const listed = [...nominated]
    .sort((a, b) => Number(verified.has(b)) - Number(verified.has(a)))
    .slice(0, SHOWN);
  const blind = query !== '' && pieces.length === 0;

  return (
    <Lab
      about={translate(
        {
          id: 'queryLab.about',
          message: '{count} made-up files, indexed in this page.',
          description: 'Lead text for the interactive QueryLab',
        },
        {count: FILE_COUNT},
      )}
      prompt={translate({
        id: 'queryLab.prompt',
        message: 'type a query.',
        description: 'Action prompt for the interactive QueryLab',
      })}
      controls={
        <InkTabs
          tabs={getPresets()}
          active={preset}
          onChange={choose}
          label={translate({
            id: 'queryLab.presets.aria',
            message: 'Example queries',
            description: 'ARIA label for example query tabs in QueryLab',
          })}
          idBase={idBase}
        />
      }>
      <div
        role="tabpanel"
        id={`${idBase}-panel-${preset}`}
        aria-labelledby={`${idBase}-tab-${preset}`}>
        <input
          className={styles.query}
          value={query}
          onChange={type}
          maxLength={18}
          size={18}
          aria-label={translate({
            id: 'queryLab.input.aria',
            message: 'Query',
            description: 'ARIA label for QueryLab input',
          })}
          placeholder={translate({
            id: 'queryLab.input.placeholder',
            message: 'type here',
            description: 'Placeholder for QueryLab input',
          })}
          spellCheck={false}
          autoCapitalize="none"
          autoCorrect="off"
          autoComplete="off"
        />

        <div className={styles.pieces}>
          {pieces.map((piece) => (
            <button
              key={piece}
              type="button"
              aria-pressed={held === piece}
              aria-label={translate(
                {
                  id: 'queryLab.piece.aria',
                  message: 'Files with the piece {piece}',
                  description: 'ARIA label for a trigram button in QueryLab',
                },
                {piece},
              )}
              onClick={() => {
                play('twig', {level: pieces.indexOf(piece) / pieces.length});
                setHeld(held === piece ? undefined : piece);
              }}>
              {piece}
            </button>
          ))}
          {blind && (
            <span className={styles.blind}>
              <Translate
                id="queryLab.blind"
                description="Message when query is shorter than 3 bytes in QueryLab">
                under three bytes there is no piece to look up
              </Translate>
            </span>
          )}
        </div>

        <svg className={styles.files} viewBox="0 0 700 176" aria-hidden="true">
          {STROKES.map((d, i) => (
            <path
              key={d}
              d={d}
              className={clsx(
                nominated.has(i) && styles.nominated,
                verified.has(i) && styles.verified,
                withHeld?.has(i) && styles.held,
              )}
              style={{'--c': i % COLS} as CSSProperties}
            />
          ))}
        </svg>

        <p className={styles.count} aria-live="polite">
          {withHeld ? (
            <span>
              <Translate
                id="queryLab.heldCount"
                description="Count of files containing the selected trigram"
                values={{
                  piece: <b>{held}</b>,
                  count: <Rolling text={String(withHeld.size)} />,
                  unit:
                    withHeld.size === 1
                      ? translate({
                          id: 'queryLab.file.one',
                          message: 'file',
                          description: 'Singular word file in QueryLab',
                        })
                      : translate({
                          id: 'queryLab.file.many',
                          message: 'files',
                          description: 'Plural word files in QueryLab',
                        }),
                }}>
                {'{piece} is in {count} {unit}'}
              </Translate>
            </span>
          ) : (
            <>
              <span>
                <Translate
                  id="queryLab.totalFiles"
                  description="Total files count in QueryLab"
                  values={{count: <Rolling text={String(FILE_COUNT)} />}}>
                  {'{count} files'}
                </Translate>
              </span>
              <span className={styles.keyNominated}>
                <Rolling text={String(nominated.size)} />{' '}
                {blind
                  ? translate({
                      id: 'queryLab.toReadAll',
                      message: 'to read, all of them',
                      description: 'Label when every file must be scanned in QueryLab',
                    })
                  : translate({
                      id: 'queryLab.nominated',
                      message: 'nominated',
                      description: 'Label for nominated file count in QueryLab',
                    })}
              </span>
              <span className={styles.keyVerified}>
                <Rolling text={String(verified.size)} />{' '}
                <Translate
                  id="queryLab.verified"
                  description="Label for verified file count in QueryLab">
                  verified
                </Translate>
              </span>
            </>
          )}
        </p>

        <ol className={styles.reads}>
          {listed.map((i) => {
            const {path, line} = FILES[i]!;
            const hit = verified.has(i);
            return (
              <li key={i} data-hit={hit ? '' : undefined}>
                <span className={styles.path}>{path}</span>
                <code>
                  <Line text={line} query={query} hit={hit} />
                </code>
                <span className={styles.verdict}>
                  {hit
                    ? translate({
                        id: 'queryLab.verdict.match',
                        message: 'match',
                        description: 'Badge for a verified matching file in QueryLab',
                      })
                    : translate({
                        id: 'queryLab.verdict.noMatch',
                        message: 'read, no match',
                        description: 'Badge for a nominated file that did not match in QueryLab',
                      })}
                </span>
              </li>
            );
          })}
        </ol>
      </div>
    </Lab>
  );
}
