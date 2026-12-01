// Prominent start card on the home page: paste a link, press Enter, done.
import {useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Icon} from '@astryxdesign/core/Icon';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {FileInput} from '@astryxdesign/core/FileInput';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {AdjustmentsHorizontalIcon, SparklesIcon} from '@heroicons/react/24/outline';
import {api, errorText, UPLOAD_ACCEPT, UPLOAD_HINT} from '../../lib/api';
import {isAllowedFile, useUploads} from '../../lib/uploads';
import {UploadList} from '../../components/UploadList';
import {parseSources} from '../../lib/format';
import {useQueue} from '../../lib/queue';
import {hrefQueue, navigate} from '../../lib/router';

export function StartCard({onMoreOptions}: {onMoreOptions: (text: string) => void}) {
  const showToast = useToast();
  const q = useQueue();
  const {addFiles} = useUploads();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    const sources = parseSources(text);
    if (!sources.length) {
      setErr('Bitte zuerst einen Link oder Dateipfad einfügen.');
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      // Default options: the server fills in everything that is not sent.
      await api('POST', '/api/jobs', {sources, options: {}});
      const dismiss = showToast({
        body: 'In der Warteschlange',
        endContent: (
          <Button
            label="Ansehen"
            variant="ghost"
            size="sm"
            onClick={() => {
              dismiss();
              navigate(hrefQueue());
            }}
          />
        ),
      });
      setText('');
      q.kick();
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card padding={6}>
      <VStack gap={4}>
        <VStack gap={1}>
          <Heading level={2}>Neues Video starten</Heading>
          <Text color="secondary">YouTube, Twitch, Kick, X, Instagram, TikTok oder eine Datei auf deinem Computer.</Text>
        </VStack>
        <form
          onSubmit={e => {
            e.preventDefault();
            submit();
          }}>
          <HStack gap={3} vAlign="start" wrap="wrap">
            <StackItem size="fill">
              <TextInput
                label="Link oder Dateipfad"
                isLabelHidden
                placeholder="Link oder Dateipfad einfügen"
                value={text}
                onChange={v => {
                  setText(v);
                  setErr(null);
                }}
                size="lg"
                hasClear
                hasSpellCheck={false}
                status={err ? {type: 'error', message: err} : undefined}
              />
            </StackItem>
            <Button
              label="Clips finden"
              variant="primary"
              size="lg"
              type="submit"
              icon={<Icon icon={SparklesIcon} />}
              isLoading={busy}
            />
          </HStack>
        </form>
        <div data-own-drop>
        <FileInput
          label="Video hochladen"
          mode="dropzone"
          isMultiple
          accept={UPLOAD_ACCEPT}
          placeholder="Video hierher ziehen oder auswählen"
          description={UPLOAD_HINT}
          value={null}
          onChange={f => {
            const list = (Array.isArray(f) ? f : f ? [f] : []).filter(isAllowedFile);
            if (list.length) addFiles(list);
          }}
        />
        </div>
        <UploadList />
        <HStack>
          <Button
            label="Mit Optionen …"
            variant="ghost"
            size="sm"
            icon={<Icon icon={AdjustmentsHorizontalIcon} size="sm" />}
            onClick={() => onMoreOptions(text)}
          />
        </HStack>
      </VStack>
    </Card>
  );
}
