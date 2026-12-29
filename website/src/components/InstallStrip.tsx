import {useId, useRef, useState, type ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import Translate, {translate} from '@docusaurus/Translate';
import {prefersReducedMotion} from '@site/src/lib/motion';
import {OutArrow} from './BloodPrimitives';
import {CopyControl} from './CopyControl';
import {InkTabs} from './InkTabs';
import styles from './InstallStrip.module.css';

type TabKey = 'terminal' | 'powershell' | 'agent' | 'source';

type InstallTab = {
  id: TabKey;
  label: string;
  copyText: string;
  ariaLabel: string;
  render: () => ReactNode;
};

function getInstallTabs(): readonly InstallTab[] {
  return [
    {
      id: 'terminal',
      label: 'macOS / Linux',
      copyText:
        "curl --proto '=https' --tlsv1.2 -fsSL https://raw.githubusercontent.com/Zozi96/spoor/main/install.sh | sh",
      ariaLabel: translate({
        id: 'installStrip.terminal.aria',
        message: 'Copy the macOS and Linux install command for spoor',
        description: 'ARIA label for copying macOS/Linux install command',
      }),
      render: () => (
        <span className={styles.cmdLine}>
          <span className={styles.prompt}>$ </span>
          <span className={styles.cmdTool}>curl</span>{' '}
          <span className={styles.cmdFlag}>--proto</span>{' '}
          <span className={styles.cmdStr}>&apos;=https&apos;</span>{' '}
          <span className={styles.cmdFlag}>--tlsv1.2</span>{' '}
          <span className={styles.cmdFlag}>-fsSL</span>{' '}
          <span className={styles.cmdUrl}>
            https://raw.githubusercontent.com/<wbr />
            Zozi96/<wbr />
            spoor/<wbr />
            main/<wbr />
            install.sh
          </span>{' '}
          <span className={styles.cmdOp}>|</span>{' '}
          <span className={styles.cmdTool}>sh</span>
        </span>
      ),
    },
    {
      id: 'powershell',
      label: 'PowerShell',
      copyText:
        'irm https://raw.githubusercontent.com/Zozi96/spoor/main/install.ps1 | iex',
      ariaLabel: translate({
        id: 'installStrip.powershell.aria',
        message: 'Copy the Windows PowerShell install command for spoor',
        description: 'ARIA label for copying Windows PowerShell install command',
      }),
      render: () => (
        <span className={styles.cmdLine}>
          <span className={styles.prompt}>PS&gt; </span>
          <span className={styles.cmdTool}>irm</span>{' '}
          <span className={styles.cmdUrl}>
            https://raw.githubusercontent.com/<wbr />
            Zozi96/<wbr />
            spoor/<wbr />
            main/<wbr />
            install.ps1
          </span>{' '}
          <span className={styles.cmdOp}>|</span>{' '}
          <span className={styles.cmdTool}>iex</span>
        </span>
      ),
    },
    {
      id: 'agent',
      label: translate({
        id: 'installStrip.agent.label',
        message: 'Ask your agent',
        description: 'Install tab label for agent-assisted installation',
      }),
      copyText: translate({
        id: 'installStrip.agent.copyText',
        message:
          'Install spoor from https://github.com/Zozi96/spoor and run spoor setup && spoor doctor',
        description: 'Prompt text copied when user asks their coding agent to install spoor',
      }),
      ariaLabel: translate({
        id: 'installStrip.agent.aria',
        message: 'Copy the setup prompt for a coding agent',
        description: 'ARIA label for copying agent setup prompt',
      }),
      render: () => (
        <span className={styles.cmdLine}>
          <span className={styles.prompt}>&gt; </span>
          <Translate
            id="installStrip.agent.display"
            description="Display text of the prompt for asking a coding agent to install spoor"
            values={{
              spoor: <span className={styles.cmdBlood}>spoor</span>,
              url: (
                <span className={styles.cmdUrl}>
                  https://github.com/<wbr />
                  Zozi96/<wbr />
                  spoor
                </span>
              ),
              and: <span className={styles.cmdOp}>&amp;&amp;</span>,
            }}>
            {'Install {spoor} from {url} and run {spoor} setup {and} {spoor} doctor'}
          </Translate>
        </span>
      ),
    },
    {
      id: 'source',
      label: translate({
        id: 'installStrip.source.label',
        message: 'From source',
        description: 'Install tab label for building from source',
      }),
      copyText:
        'git clone https://github.com/Zozi96/spoor.git && cd spoor\nblood pkg fetch && ./build.sh',
      ariaLabel: translate({
        id: 'installStrip.source.aria',
        message: 'Copy the build-from-source commands for spoor',
        description: 'ARIA label for copying build-from-source commands',
      }),
      render: () => (
        <>
          <span className={styles.cmdLine}>
            <span className={styles.prompt}>$ </span>
            <span className={styles.cmdTool}>git</span> clone{' '}
            <span className={styles.cmdUrl}>
              https://github.com/<wbr />
              Zozi96/<wbr />
              spoor.git
            </span>{' '}
            <span className={styles.cmdOp}>&amp;&amp;</span>{' '}
            <span className={styles.cmdTool}>cd</span> spoor
          </span>
          <span className={styles.cmdLine}>
            <span className={styles.prompt}>$ </span>
            <span className={styles.cmdBlood}>blood</span> pkg fetch{' '}
            <span className={styles.cmdOp}>&amp;&amp;</span>{' '}
            <span className={styles.cmdBlood}>./build.sh</span>
          </span>
        </>
      ),
    },
  ];
}

export function InstallStrip({className}: {className?: string}) {
  const baseId = useId();
  const [active, setActive] = useState<TabKey>('terminal');
  const linesRef = useRef<HTMLDivElement>(null);

  const installTabs = getInstallTabs();
  const currentTab =
    installTabs.find((t) => t.id === active) ?? installTabs[0]!;

  const sweep = () => {
    const el = linesRef.current;
    if (!el || prefersReducedMotion()) return;
    el.removeAttribute('data-sweep');
    // Restart the CSS animation when copy is pressed twice in a row.
    void el.offsetWidth;
    el.setAttribute('data-sweep', '');
  };

  return (
    <div className={clsx(styles.wrap, className)}>
      <InkTabs
        tabs={installTabs}
        active={active}
        onChange={setActive}
        label={translate({
          id: 'installStrip.tablist.label',
          message: 'Install method',
          description: 'ARIA label for install method tabs',
        })}
        idBase={baseId}
      />

      <div
        role="tabpanel"
        id={`${baseId}-panel-${currentTab.id}`}
        aria-labelledby={`${baseId}-tab-${currentTab.id}`}
        className={styles.commandBox}>
        <div ref={linesRef} className={styles.lines}>
          <div key={currentTab.id} className={styles.linesIn}>
            {currentTab.render()}
          </div>
        </div>
        <CopyControl
          text={currentTab.copyText}
          label={currentTab.ariaLabel}
          onCopied={sweep}
          compact
        />
      </div>

      <div className={styles.metaRow}>
        <span>
          <Translate
            id="installStrip.meta"
            description="Platform and license summary below install strip">
            MIT licensed. Linux x64/arm64, macOS arm64, and Windows x64, SHA-256 verified.
          </Translate>
        </span>
        <span className={styles.links}>
          <Link to="/docs/install">
            <Translate
              id="installStrip.guideLink"
              description="Link label to install guide below install strip">
              Install guide
            </Translate>
          </Link>
          <a
            href="https://github.com/Zozi96/spoor"
            target="_blank"
            rel="noopener noreferrer">
            GitHub<OutArrow />
          </a>
        </span>
      </div>
    </div>
  );
}
