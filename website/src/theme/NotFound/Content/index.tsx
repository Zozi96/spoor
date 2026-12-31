import type {ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import Translate from '@docusaurus/Translate';
import type {Props} from '@theme/NotFound/Content';
import {TrackLine} from '@site/src/components/BloodPrimitives';
import {Mascot} from '@site/src/components/Mascot';
import styles from './styles.module.css';

export default function NotFoundContent({className}: Props): ReactNode {
  return (
    <main className={clsx(styles.page, className)}>
      <Mascot pose="lost" className={styles.mascot} />
      <h1>
        <Translate id="theme.NotFound.title" description="The title of the 404 page">
          The trail goes cold
        </Translate>
      </h1>
      <p>
        <Translate id="theme.NotFound.p1" description="The first paragraph of the 404 page">
          There is no page at this address. It may have moved.
        </Translate>
      </p>
      <p>
        <Translate
          id="theme.NotFound.p2"
          description="The second paragraph of the 404 page with links to home and docs"
          values={{
            homeLink: (
              <Link to="/">
                <Translate
                  id="theme.NotFound.homeLink"
                  description="Link label for the home page on the 404 page">
                  home page
                </Translate>
              </Link>
            ),
            docsLink: (
              <Link to="/docs/intro">
                <Translate
                  id="theme.NotFound.docsLink"
                  description="Link label for the docs on the 404 page">
                  docs
                </Translate>
              </Link>
            ),
          }}>
          {'Pick it up again from the {homeLink} or the {docsLink}.'}
        </Translate>
      </p>
      <TrackLine />
    </main>
  );
}
