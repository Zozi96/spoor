import {useState, type ReactNode} from 'react';
import {translate} from '@docusaurus/Translate';
import {panOf, play} from '@site/src/lib/sound';
import {Lab} from './Lab';
import styles from './ToolsLab.module.css';

function getTools() {
  return [
    {
      name: 'search_code',
      kind: 'read-only' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.readOnly',
        message: 'read-only',
        description: 'Badge label for read-only MCP tools',
      }),
      does: translate({
        id: 'toolsLab.search_code',
        message: 'Regex, literal, boolean and proximity search, with every search flag of the CLI.',
        description: 'Description of the search_code MCP tool',
      }),
    },
    {
      name: 'find_files',
      kind: 'read-only' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.readOnly',
        message: 'read-only',
        description: 'Badge label for read-only MCP tools',
      }),
      does: translate({
        id: 'toolsLab.find_files',
        message: 'File names, paths, globs and types, straight from daemon memory.',
        description: 'Description of the find_files MCP tool',
      }),
    },
    {
      name: 'read_code',
      kind: 'read-only' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.readOnly',
        message: 'read-only',
        description: 'Badge label for read-only MCP tools',
      }),
      does: translate({
        id: 'toolsLab.read_code',
        message: 'One definition, a line window or an outline of a file, with content hashes.',
        description: 'Description of the read_code MCP tool',
      }),
    },
    {
      name: 'graph',
      kind: 'read-only' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.readOnly',
        message: 'read-only',
        description: 'Badge label for read-only MCP tools',
      }),
      does: translate({
        id: 'toolsLab.graph',
        message: 'Symbols and the code graph: callers, callees, impact, call paths, dead code.',
        description: 'Description of the graph MCP tool',
      }),
    },
    {
      name: 'workspace_changes',
      kind: 'read-only' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.readOnly',
        message: 'read-only',
        description: 'Badge label for read-only MCP tools',
      }),
      does: translate({
        id: 'toolsLab.workspace_changes',
        message: 'What changed: files, symbols, or references left dangling by a delete or a rename.',
        description: 'Description of the workspace_changes MCP tool',
      }),
    },
    {
      name: 'edit_code',
      kind: 'writes' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.writes',
        message: 'writes',
        description: 'Badge label for mutating MCP tools',
      }),
      does: translate({
        id: 'toolsLab.edit_code',
        message: 'Rename, replace, edit or insert. Edits of several files are a dry-run diff first.',
        description: 'Description of the edit_code MCP tool',
      }),
    },
    {
      name: 'index_manage',
      kind: 'writes' as const,
      kindLabel: translate({
        id: 'toolsLab.kind.writes',
        message: 'writes',
        description: 'Badge label for mutating MCP tools',
      }),
      does: translate({
        id: 'toolsLab.index_manage',
        message: 'The index: its status, a build, or dropping it.',
        description: 'Description of the index_manage MCP tool',
      }),
    },
  ];
}

/** The seven tools an agent sees, and what each one is for. */
export function ToolsLab(): ReactNode {
  const [at, setAt] = useState(0);
  const tools = getTools();
  const tool = tools[at]!;
  return (
    <Lab
      about={translate({
        id: 'toolsLab.about',
        message: 'what an agent gets from spoor mcp.',
        description: 'Lead text for the interactive ToolsLab',
      })}
      prompt={translate({
        id: 'toolsLab.prompt',
        message: 'pick a tool.',
        description: 'Action prompt for the interactive ToolsLab',
      })}>
      <ul className={styles.tools}>
        {tools.map(({name}, i) => (
          <li key={name}>
            <button
              type="button"
              aria-pressed={i === at}
              onClick={(e) => {
                if (i !== at) play('stamp', {pan: panOf(e.currentTarget.getBoundingClientRect().left), gain: 0.8});
                setAt(i);
              }}>
              {name}
            </button>
          </li>
        ))}
      </ul>
      <p key={at} className={styles.does} aria-live="polite">
        <span data-kind={tool.kind}>{tool.kindLabel}</span> {tool.does}
      </p>
    </Lab>
  );
}
