import type {ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import Translate, {translate} from '@docusaurus/Translate';
import Layout from '@theme/Layout';
import {
  BloodDrips,
  BloodStamp,
  OutArrow,
  SpoorPaw,
  TrackLine,
} from '@site/src/components/BloodPrimitives';
import {HeroScene} from '@site/src/components/HeroScene';
import {InkLink} from '@site/src/components/InkLink';
import {InstallStrip} from '@site/src/components/InstallStrip';
import headline from '@generated/benchmarks/default/headline.json';
import {BenchmarkChart} from '@site/src/components/BenchmarkChart';
import {BloodAnatomy} from '@site/src/components/BloodAnatomy';
import {BudgetLab} from '@site/src/components/BudgetLab';
import {DaemonLab} from '@site/src/components/DaemonLab';
import {GroundPrint} from '@site/src/components/GroundPrint';
import {Mascot} from '@site/src/components/Mascot';
import {QueryLab} from '@site/src/components/QueryLab';
import {ToolsLab} from '@site/src/components/ToolsLab';

import styles from './index.module.css';

function Hero() {
  return (
    <header className={styles.hero}>
      <h1 className={styles.heroTitle}>
        <span className={styles.titleLine}>
          <span>
            <Translate id="home.hero.line1" description="First line of the homepage hero headline">
              Code search
            </Translate>
          </span>
        </span>{' '}
        <span className={styles.titleLine}>
          <span>
            <Translate id="home.hero.line2" description="Second line of the homepage hero headline">
              your agent
            </Translate>
          </span>
        </span>{' '}
        <span className={clsx(styles.titleLine, styles.titleLast)}>
          <span>
            <Translate id="home.hero.line3" description="Third line first word of the homepage hero headline">
              can
            </Translate>
          </span>{' '}
          <em>
            <Translate id="home.hero.line3em" description="Emphasized final word of the homepage hero headline">
              afford
            </Translate>
          </em>
        </span>
      </h1>

      <div className={styles.heroCopy}>
        <p className={styles.heroLead}>
          <Translate
            id="home.hero.lead"
            description="Homepage hero lead paragraph with stamped anchor links"
            values={{
              indexStamp: (
                <BloodStamp href="#architecture">
                  <Translate id="home.hero.stamp.index" description="Stamped link to architecture section">
                    indexes your repo once
                  </Translate>
                </BloodStamp>
              ),
              daemonStamp: (
                <BloodStamp href="#daemon">
                  <Translate id="home.hero.stamp.daemon" description="Stamped link to daemon section">
                    resident daemon
                  </Translate>
                </BloodStamp>
              ),
              speedStamp: (
                <BloodStamp href="#benchmarks">
                  <Translate id="home.hero.stamp.speed" description="Stamped link to benchmarks section">
                    milliseconds
                  </Translate>
                </BloodStamp>
              ),
              budgetStamp: (
                <BloodStamp href="#budget">
                  <Translate id="home.hero.stamp.budget" description="Stamped link to budget section">
                    hard token budget
                  </Translate>
                </BloodStamp>
              ),
            }}>
            {'spoor {indexStamp}, answers from a {daemonStamp} in {speedStamp}, and cuts every reply to a {budgetStamp} before it reaches the context window.'}
          </Translate>
        </p>
        <p className={styles.heroWarning}>
          <Translate
            id="home.hero.warning"
            description="Pre-alpha disclaimer under the hero lead"
            values={{
              badge: (
                <b>
                  <Translate id="home.hero.warning.badge" description="Bold prefix in pre-alpha disclaimer">
                    early pre-alpha.
                  </Translate>
                </b>
              ),
              bloodLink: <a href="#forged-in-blood">Blood</a>,
              limitsLink: (
                <Link to="/docs/limits">
                  <Translate id="home.hero.warning.limitsLink" description="Link to status and limits page">
                    status and limits
                  </Translate>
                </Link>
              ),
            }}>
            {'{badge} built with {bloodLink} (pre-alpha). reads code as text, no AST or PCRE. {limitsLink}'}
          </Translate>
        </p>
        <InstallStrip />
      </div>

      <HeroScene
        fieldClassName={styles.heroField}
        terminalClassName={styles.heroTerminal}
      />
    </header>
  );
}

function getAgents() {
  return [
    {
      name: 'Claude Code',
      summary: translate({
        id: 'home.agents.claude',
        message: 'MCP, hooks, skill, rules',
        description: 'Integration summary for Claude Code',
      }),
    },
    {
      name: 'Antigravity',
      summary: translate({
        id: 'home.agents.antigravity',
        message: 'Plugin, hooks, skill, rules',
        description: 'Integration summary for Antigravity',
      }),
    },
    {
      name: 'Codex',
      summary: translate({
        id: 'home.agents.codex',
        message: 'MCP, hooks, AGENTS.md',
        description: 'Integration summary for Codex',
      }),
    },
    {
      name: 'OpenCode',
      summary: translate({
        id: 'home.agents.opencode',
        message: 'JS plugin, MCP V1/V2',
        description: 'Integration summary for OpenCode',
      }),
    },
    {
      name: 'Grok Build',
      summary: translate({
        id: 'home.agents.grok',
        message: 'TUI and desktop, hooks',
        description: 'Integration summary for Grok Build',
      }),
    },
    {
      name: 'Hermes Agent',
      summary: translate({
        id: 'home.agents.hermes',
        message: 'Python plugin, MCP, skill',
        description: 'Integration summary for Hermes Agent',
      }),
    },
    {
      name: 'Factory Droid',
      summary: translate({
        id: 'home.agents.droid',
        message: 'MCP, hooks, skill, AGENTS.md',
        description: 'Integration summary for Factory Droid',
      }),
    },
  ];
}

function getManualLinks() {
  return [
    {
      title: translate({
        id: 'home.manual.install.title',
        message: 'Install',
        description: 'Field manual title for Install',
      }),
      sub: translate({
        id: 'home.manual.install.sub',
        message: 'Prebuilt binary, checksums, source build',
        description: 'Field manual subtitle for Install',
      }),
      to: '/docs/install',
    },
    {
      title: translate({
        id: 'home.manual.commands.title',
        message: 'Commands',
        description: 'Field manual title for Commands',
      }),
      sub: translate({
        id: 'home.manual.commands.sub',
        message: 'Flags, defaults and exit codes',
        description: 'Field manual subtitle for Commands',
      }),
      to: '/docs/commands',
    },
    {
      title: translate({
        id: 'home.manual.mcp.title',
        message: 'MCP server',
        description: 'Field manual title for MCP server',
      }),
      sub: translate({
        id: 'home.manual.mcp.sub',
        message: 'Seven tools, session memory, timeouts',
        description: 'Field manual subtitle for MCP server',
      }),
      to: '/docs/mcp',
    },
    {
      title: translate({
        id: 'home.manual.howItWorks.title',
        message: 'How it works',
        description: 'Field manual title for How it works',
      }),
      sub: translate({
        id: 'home.manual.howItWorks.sub',
        message: 'Index segments, daemon and budget',
        description: 'Field manual subtitle for How it works',
      }),
      to: '/docs/how-it-works',
    },
    {
      title: translate({
        id: 'home.manual.glossary.title',
        message: 'Glossary',
        description: 'Field manual title for Glossary',
      }),
      sub: translate({
        id: 'home.manual.glossary.sub',
        message: 'What each term means here',
        description: 'Field manual subtitle for Glossary',
      }),
      to: '/docs/glossary',
    },
    {
      title: translate({
        id: 'home.manual.changelog.title',
        message: 'Changelog',
        description: 'Field manual title for Changelog',
      }),
      sub: translate({
        id: 'home.manual.changelog.sub',
        message: 'What changed in each release',
        description: 'Field manual subtitle for Changelog',
      }),
      to: '/docs/changelog',
    },
  ];
}

/** A section: its name and a few words in the rail, what it shows beside them. */
function Band({
  id,
  title,
  about,
  className,
  children,
}: {
  id: string;
  title: string;
  about?: ReactNode;
  className?: string;
  children: ReactNode;
}): ReactNode {
  return (
    <section
      id={id}
      className={clsx(styles.band, className)}
      aria-labelledby={`${id}-title`}>
      <div className={styles.rail}>
        <h2 id={`${id}-title`}>{title}</h2>
        {about}
      </div>
      <div className={styles.stage}>{children}</div>
    </section>
  );
}

export default function Home(): ReactNode {
  const agents = getAgents();
  const manualLinks = getManualLinks();

  return (
    <Layout
      title={translate({
        id: 'home.meta.title',
        message: 'Indexed code search for agents',
        description: 'Homepage HTML title suffix',
      })}
      description={translate({
        id: 'home.meta.description',
        message:
          'spoor is indexed code search built for coding agents, written in Blood. Mmap trigram index, global daemon, token-budgeted output, 7-tool MCP server.',
        description: 'Homepage meta description',
      })}>
      <Hero />
      <main>
        <Band
          id="benchmarks"
          title={translate({
            id: 'home.band.benchmarks.title',
            message: 'Measured, not promised',
            description: 'Heading for the benchmarks band on the homepage',
          })}
          about={
            <p>
              <Translate
                id="home.band.benchmarks.about"
                description="Description for the benchmarks band on the homepage">
                both bars leave the line together. the red one stops when spoor has its
                answer; the hatching is how long you would still be waiting.
              </Translate>
            </p>
          }>
          <BenchmarkChart runs={headline} showDetailsLink />
        </Band>

        <Band
          id="architecture"
          title={translate({
            id: 'home.band.architecture.title',
            message: 'Facts, never verdicts',
            description: 'Heading for the architecture band on the homepage',
          })}
          about={
            <>
              <p>
                <Translate
                  id="home.band.architecture.about1"
                  description="First paragraph in the architecture band">
                  a query is cut into three-byte pieces that look up files in a
                  memory-mapped index.
                </Translate>
              </p>
              <p>
                <Translate
                  id="home.band.architecture.about2"
                  description="Second paragraph in the architecture band">
                  the index only nominates. every match is verified in the live file, so a
                  stale index can over-include but never hides a hit.
                </Translate>
              </p>
              <p>
                <Link to="/docs/how-it-works">
                  <Translate
                    id="home.band.architecture.link"
                    description="Link to how-it-works doc in the architecture band">
                    how it works
                  </Translate>
                </Link>
              </p>
            </>
          }>
          <QueryLab />
        </Band>

        <Band
          id="daemon"
          title={translate({
            id: 'home.band.daemon.title',
            message: 'One resident daemon',
            description: 'Heading for the daemon band on the homepage',
          })}
          about={
            <>
              <p>
                <Translate
                  id="home.band.daemon.about"
                  description="Description for the daemon band">
                  it serves every repo you have over authenticated loopback TCP. watch
                  events drain synchronously at query time, keeping results fresh.
                </Translate>
              </p>
              <Mascot pose="resting" className={styles.railMascot} />
            </>
          }>
          <DaemonLab />
        </Band>

        <Band
          id="budget"
          title={translate({
            id: 'home.band.budget.title',
            message: 'Output that fits',
            description: 'Heading for the budget band on the homepage',
          })}
          about={
            <p>
              <Translate
                id="home.band.budget.about"
                description="Description for the budget band">
                a hard token budget, measured on the rendered output at 4 bytes per token.
                what does not fit is counted, never dropped in silence.
              </Translate>
            </p>
          }>
          <BudgetLab />
        </Band>

        <Band
          id="tools"
          title={translate({
            id: 'home.band.tools.title',
            message: 'Seven MCP tools',
            description: 'Heading for the MCP tools band on the homepage',
          })}
          about={
            <p>
              <Translate
                id="home.band.tools.about"
                description="Description for the MCP tools band"
                values={{cmd: <code>spoor setup</code>}}>
                {'one command wires the server and the native integrations for seven agents, offline: {cmd}.'}
              </Translate>
            </p>
          }>
          <ToolsLab />
        </Band>

        <Band
          id="forged-in-blood"
          title={translate({
            id: 'home.band.blood.title',
            message: 'Forged in Blood',
            description: 'Heading for the Blood language band on the homepage',
          })}
          className={styles.bloodBand}
          about={
            <>
              <p>
                <Translate
                  id="home.band.blood.about"
                  description="Description for the Blood language band"
                  values={{
                    bloodLink: (
                      <a
                        href="https://github.com/anomalyco/blood"
                        target="_blank"
                        rel="noopener noreferrer">
                        Blood
                      </a>
                    ),
                  }}>
                  {"written entirely in Anomaly's {bloodLink}: typed effects, compile-time ownership with no garbage collector, and native binaries."}
                </Translate>
              </p>
              <p>
                <a
                  href="https://blood-lang.org/"
                  target="_blank"
                  rel="noopener noreferrer">
                  blood-lang.org<OutArrow />
                </a>
              </p>
            </>
          }>
          <BloodAnatomy />
          <BloodDrips />
        </Band>

        <Band
          id="integrations"
          title={translate({
            id: 'home.band.integrations.title',
            message: 'Native in your agent',
            description: 'Heading for the integrations band on the homepage',
          })}
          className={styles.afterDrips}
          about={
            <p>
              <Translate
                id="home.band.integrations.about"
                description="Description for the integrations band"
                values={{cmd: <code>spoor doctor</code>}}>
                {'hooks send compatible grep calls to the index, session start warms the daemon, and {cmd} checks the binary, daemon and configs. reversible at any time.'}
              </Translate>
            </p>
          }>
          <ul className={styles.agentGrid}>
            {agents.map((a) => (
              <li key={a.name}>
                <InkLink className={styles.agentCell} to="/docs/integrations">
                  <span className={styles.agentName}>{a.name}</span>
                  <span className={styles.agentSummary}>{a.summary}</span>
                  <SpoorPaw className={styles.agentPaw} />
                </InkLink>
              </li>
            ))}
          </ul>
        </Band>

        <Band
          id="the-name"
          title={translate({
            id: 'home.band.name.title',
            message: 'The name',
            description: 'Heading for the name etymology band on the homepage',
          })}
          about={
            <>
              <p>
                <Translate
                  id="home.band.name.about"
                  description="Description for the name etymology band">
                  a tracker reads the ground instead of walking the whole forest. so does an
                  index.
                </Translate>
              </p>
              <Mascot className={clsx(styles.railMascot, styles.railMascotTall)} />
              <p>
                <Link to="/docs/mascot">
                  <Translate
                    id="home.band.name.mascot"
                    description="Link from the name band of the homepage to the page about the mascot">
                    meet the hound
                  </Translate>
                </Link>
              </p>
            </>
          }>
          <GroundPrint />
        </Band>

        <TrackLine />

        <Band
          id="field-manual"
          title={translate({
            id: 'home.band.manual.title',
            message: 'Field manual',
            description: 'Heading for the field manual band on the homepage',
          })}>
          <ul className={styles.manualList}>
            {manualLinks.map((entry) => (
              <li key={entry.to}>
                <InkLink className={styles.manualLink} to={entry.to}>
                  <span className={styles.manualName}>{entry.title}</span>
                  <span className={styles.manualSub}>{entry.sub}</span>
                </InkLink>
              </li>
            ))}
          </ul>
        </Band>
      </main>
    </Layout>
  );
}
