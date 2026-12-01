// Saved looks: apply, delete and save the current look as a template (GET/POST/DELETE /api/templates).
import {useCallback, useEffect, useState} from 'react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {CheckIcon, Square3Stack3DIcon, TrashIcon} from '@heroicons/react/24/outline';
import {api, enc, errorText, type ClipEdit, type Template} from '../../lib/api';
import {LAYOUT_LABEL, slug, STYLE_LABEL} from '../../lib/format';
import {canonEdit} from './editorModel';
import type {EditorApi} from './useEditorState';

function describe(t: Template): string {
  const e = canonEdit(t.edit);
  const bits = [e.style ? `Stil ${STYLE_LABEL[e.style] || e.style}` : 'Stil vom Lauf'];
  if (e.layout) bits.push(LAYOUT_LABEL[e.layout] || e.layout);
  const n = Object.keys(e.style_overrides).length;
  if (n) bits.push(`${n} ${n === 1 ? 'Anpassung' : 'Anpassungen'}`);
  if (e.captions === false) bits.push('ohne Untertitel');
  if (e.hook === false) bits.push('ohne Hook');
  return bits.join(' · ');
}

export function TemplatesPanel({ed}: {ed: EditorApi}) {
  const showToast = useToast();
  const [list, setList] = useState<Template[] | null>(null);
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<Template | null>(null);

  const load = useCallback(async () => {
    try {
      setList(await api<Template[]>('GET', '/api/templates'));
    } catch {
      setList(l => l || []);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const v = name.trim().toLowerCase();
  const hit = v ? (list || []).find(t => t.name.toLowerCase() === v || t.id === slug(v)) : undefined;

  const apply = (t: Template) => {
    ed.set(d => {
      const tpl = canonEdit(t.edit);
      const cx = d.crop_x;
      Object.assign(d, tpl);
      d.crop_x = cx; // the crop position belongs to this clip
    });
    showToast({
      body: `Vorlage «${t.name}» angewendet. Mit «Speichern» übernehmen.`,
      endContent: <Button label="Rückgängig" variant="ghost" size="sm" onClick={ed.undo} />,
    });
  };

  const saveTemplate = async () => {
    const n = name.trim();
    if (!n) return;
    const edit: Partial<ClipEdit> = canonEdit(ed.draft);
    delete edit.crop_x;
    setSaving(true);
    try {
      await api('POST', '/api/templates', {name: n, edit});
      setName('');
      showToast({body: `Vorlage «${n}» gespeichert.`});
      await load();
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
    setSaving(false);
  };

  const remove = async () => {
    if (!del) return;
    const t = del;
    setDel(null);
    try {
      await api('DELETE', `/api/templates/${enc(t.id)}`);
      setList(l => (l || []).filter(x => x.id !== t.id));
      showToast({body: `Vorlage «${t.name}» gelöscht.`});
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  return (
    <VStack gap={6}>
      <VStack gap={3}>
        <Heading level={3}>Vorlage anwenden</Heading>
        {list === null ? (
          <Skeleton height="3rem" />
        ) : list.length === 0 ? (
          <EmptyState
            icon={<Icon icon={Square3Stack3DIcon} size="lg" color="secondary" />}
            title="Noch keine Vorlagen"
            description="Speichere unten deinen Look – dann kannst du ihn bei anderen Clips mit einem Klick verwenden."
          />
        ) : (
          <VStack gap={2}>
            {list.map(t => (
              <HStack key={t.id} gap={2} vAlign="center">
                <StackItem size="fill">
                  <VStack gap={0.5}>
                    <Text weight="semibold">{t.name}</Text>
                    <Text type="supporting" color="secondary">{describe(t)}</Text>
                  </VStack>
                </StackItem>
                <Button label="Anwenden" size="sm" onClick={() => apply(t)} />
                <IconButton
                  label={`Vorlage «${t.name}» löschen`}
                  tooltip="Löschen"
                  size="sm"
                  variant="ghost"
                  icon={<Icon icon={TrashIcon} size="sm" />}
                  onClick={() => setDel(t)}
                />
              </HStack>
            ))}
          </VStack>
        )}
      </VStack>

      <form
        onSubmit={e => {
          e.preventDefault();
          saveTemplate();
        }}>
        <VStack gap={3}>
          <Heading level={3}>Aktuellen Look speichern</Heading>
          <HStack gap={2} vAlign="end" wrap="wrap">
            <StackItem size="fill">
              <TextInput label="Name der Vorlage" value={name} onChange={setName} placeholder="z. B. Mein Podcast-Look" />
            </StackItem>
            <Button
              label="Als Vorlage speichern"
              variant="primary"
              type="submit"
              icon={<Icon icon={CheckIcon} size="sm" />}
              isDisabled={!v}
              isLoading={saving}
            />
          </HStack>
          {hit && <Text type="supporting" color="secondary">{`Ersetzt die bestehende Vorlage «${hit.name}».`}</Text>}
          <Text type="supporting" color="secondary">
            Speichert Stil, Farben, Grösse, Höhe, Bildaufteilung, Hook und Untertitel an/aus – nicht den Bildausschnitt.
          </Text>
        </VStack>
      </form>

      <AlertDialog
        isOpen={!!del}
        onOpenChange={o => !o && setDel(null)}
        title={del ? `«${del.name}» löschen?` : ''}
        description="Das lässt sich nicht rückgängig machen."
        actionLabel="Löschen"
        cancelLabel="Abbrechen"
        onAction={remove}
      />
    </VStack>
  );
}
