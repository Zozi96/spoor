import type {ReactNode} from 'react';
import clsx from 'clsx';
import {translate} from '@docusaurus/Translate';
import useBaseUrl from '@docusaurus/useBaseUrl';
import styles from './Mascot.module.css';

/** The size of each drawing, from its viewBox. */
const POSES = {
  base: [320, 400],
  trail: [560, 330],
  found: [340, 420],
  lost: [420, 420],
  resting: [520, 300],
} as const;

export type MascotPose = keyof typeof POSES;

function altText(pose: MascotPose): string {
  switch (pose) {
    case 'base':
      return translate({
        id: 'mascot.base.alt',
        message: 'The spoor mascot, a bloodhound detective, looking through a magnifying glass',
        description: 'Alt text of the mascot in its main pose',
      });
    case 'trail':
      return translate({
        id: 'mascot.trail.alt',
        message: 'The spoor mascot following a trail with its nose to the ground',
        description: 'Alt text of the mascot following a trail',
      });
    case 'found':
      return translate({
        id: 'mascot.found.alt',
        message: 'The spoor mascot holding up a file with the matching line marked in red',
        description: 'Alt text of the mascot with a search result',
      });
    case 'lost':
      return translate({
        id: 'mascot.lost.alt',
        message: 'The spoor mascot looking puzzled beside its dropped magnifying glass',
        description: 'Alt text of the mascot on the 404 page',
      });
    case 'resting':
      return translate({
        id: 'mascot.resting.alt',
        message: 'The spoor mascot lying down with one eye open',
        description: 'Alt text of the mascot that stands for the daemon',
      });
  }
}

/**
 * The bloodhound detective. The drawings are copies of docs/assets/mascot-*.svg
 * and work on both grounds. `aside` sets one beside the text of a doc.
 */
export function Mascot({
  pose = 'base',
  aside = false,
  className,
}: {
  pose?: MascotPose;
  aside?: boolean;
  className?: string;
}): ReactNode {
  const [width, height] = POSES[pose];
  return (
    <img
      className={clsx(styles.mascot, aside && styles.aside, className)}
      src={useBaseUrl(`/img/mascot/${pose}.svg`)}
      alt={altText(pose)}
      width={width}
      height={height}
      decoding="async"
    />
  );
}
