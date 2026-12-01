// Rows for running uploads: name, size, progress bar, percent, cancel.
import {Button} from '@astryxdesign/core/Button';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {useUploads, type UploadItem} from '../lib/uploads';

const fmtSize = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);

function Row({it}: {it: UploadItem}) {
  const {cancel, dismiss} = useUploads();
  const pct = Math.round(it.progress * 100);
  const failed = it.state === 'error';
  return (
    <VStack gap={1}>
      <HStack gap={3} vAlign="center">
        <StackItem size="fill">
          <Text>{it.name}</Text>
        </StackItem>
        <Text color="secondary">{fmtSize(it.size)}</Text>
        <Button
          label={it.state === 'uploading' ? 'Abbrechen' : 'Schliessen'}
          variant="ghost"
          size="sm"
          onClick={() => (it.state === 'uploading' ? cancel(it.id) : dismiss(it.id))}
        />
      </HStack>
      <HStack gap={3} vAlign="center">
        <StackItem size="fill">
          <ProgressBar
            label={`Hochladen: ${it.name}`}
            isLabelHidden
            value={pct}
            variant={failed ? 'error' : it.state === 'done' ? 'success' : 'accent'}
            isIndeterminate={it.state === 'starting'}
          />
        </StackItem>
        <Text color="secondary">
          {failed ? 'Fehler' : it.state === 'done' ? 'Fertig' : it.state === 'starting' ? 'Starte …' : `${pct} %`}
        </Text>
      </HStack>
      {it.note ? <Text color="secondary">{it.note}</Text> : null}
    </VStack>
  );
}

export function UploadList() {
  const {items} = useUploads();
  if (!items.length) return null;
  return (
    <VStack gap={3}>
      {items.map(it => (
        <Row key={it.id} it={it} />
      ))}
    </VStack>
  );
}
