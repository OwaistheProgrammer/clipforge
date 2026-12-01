// Whole-window file drop: overlay while files are dragged over the app; dropping uploads and starts jobs.
// Also shows a small panel with the upload rows on every page except home (home shows them in the start card).
import {useEffect, useRef, useState} from 'react';
import * as stylex from '@stylexjs/stylex';
import {Card} from '@astryxdesign/core/Card';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {isAllowedFile, useUploads} from '../lib/uploads';
import {hrefVideos, navigate, useRoute} from '../lib/router';
import {UploadList} from './UploadList';

const styles = stylex.create({
  overlay: {
    position: 'fixed',
    inset: 0,
    zIndex: 1000,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 'var(--spacing-2)',
    backgroundColor: 'var(--color-overlay)',
    color: 'var(--color-on-dark)',
    borderStyle: 'dashed',
    borderWidth: 'var(--border-width)',
    borderColor: 'var(--color-on-dark)',
    pointerEvents: 'none',
    textAlign: 'center',
    padding: 'var(--spacing-6)',
  },
  panel: {
    position: 'fixed',
    insetInlineEnd: 'var(--spacing-4)',
    insetBlockEnd: 'var(--spacing-4)',
    zIndex: 900,
    inlineSize: 'min(24rem, calc(100vw - var(--spacing-8)))',
  },
});

const hasFiles = (e: DragEvent) => !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');

export function GlobalDrop() {
  const {addFiles, items} = useUploads();
  const showToast = useToast();
  const route = useRoute();
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  const addRef = useRef(addFiles);
  addRef.current = addFiles;
  const toastRef = useRef(showToast);
  toastRef.current = showToast;

  useEffect(() => {
    const end = () => {
      depth.current = 0;
      setOver(false);
    };
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current += 1;
      setOver(true);
    };
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setOver(false);
    };
    const overEv = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault(); // allow drop (also stops the browser opening the file)
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      end();
      // The start card's drop area handles its own drops.
      if ((e.target as Element | null)?.closest?.('[data-own-drop]')) return;
      const all = Array.from(e.dataTransfer?.files || []);
      const ok = all.filter(isAllowedFile);
      if (all.length > ok.length) {
        toastRef.current({body: 'Dieser Dateityp wird nicht unterstützt.'});
      }
      if (ok.length) {
        addRef.current(ok);
        navigate(hrefVideos());
      }
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') end();
    };
    window.addEventListener('dragenter', enter);
    window.addEventListener('dragleave', leave);
    window.addEventListener('dragover', overEv);
    window.addEventListener('drop', drop);
    window.addEventListener('dragend', end);
    window.addEventListener('keydown', key);
    window.addEventListener('blur', end);
    return () => {
      window.removeEventListener('dragenter', enter);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('dragover', overEv);
      window.removeEventListener('drop', drop);
      window.removeEventListener('dragend', end);
      window.removeEventListener('keydown', key);
      window.removeEventListener('blur', end);
    };
  }, []);

  return (
    <>
      {over ? (
        <div {...stylex.props(styles.overlay)} role="presentation">
          <Heading level={1}>Loslassen, um Clips zu machen</Heading>
          <Text>Die Videos werden hochgeladen und gleich bearbeitet.</Text>
        </div>
      ) : null}
      {items.length && route.page !== 'videos' ? (
        <div {...stylex.props(styles.panel)}>
          <Card padding={4}>
            <UploadList />
          </Card>
        </div>
      ) : null}
    </>
  );
}
