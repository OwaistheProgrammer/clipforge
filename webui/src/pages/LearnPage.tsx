// Gelernt: what ClipForge learned from decisions and posted clips; suggestions are applied by a click.
// Page frame like RadarPage (header with divider, padded content, stacked sections).
import {useCallback, useEffect, useState} from 'react';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {List, ListItem} from '@astryxdesign/core/List';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {AcademicCapIcon} from '@heroicons/react/24/outline';
import {applyLearn, errorText, getLearn, resetLearn, type LearnView} from '../lib/api';
import {useDocumentTitle} from '../lib/router';

const show = (v: unknown): string => {
  if (typeof v === 'boolean') return v ? 'an' : 'aus';
  if (v === null || v === undefined) return '–';
  if (typeof v === 'number') return v.toLocaleString('de-CH');
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
};

export function LearnPage() {
  const showToast = useToast();
  const [view, setView] = useState<LearnView | null>(null);
  const [error, setError] = useState('');
  const [busyKey, setBusyKey] = useState('');
  useDocumentTitle('Gelernt – ClipForge');

  const load = useCallback(async () => {
    try {
      setView(await getLearn());
      setError('');
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (key: string, fn: () => Promise<LearnView>) => {
    setBusyKey(key);
    try {
      setView(await fn());
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    } finally {
      setBusyKey('');
    }
  };

  const info = view?.info;
  const applied = view ? Object.entries(view.applied) : [];

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <VStack gap={1}>
            <Heading level={1}>Gelernt</Heading>
            <Text color="secondary">
              ClipForge lernt aus deinen Entscheiden in der Prüfliste (annehmen, ablehnen, kürzen, Editor) und aus den Zahlen deiner geposteten Clips. Nichts ändert sich von selbst: du übernimmst Vorschläge mit einem Klick.
            </Text>
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={8}>
            {error && <Banner status="error" title="Die Lern-Daten sind nicht erreichbar." description={error} />}
            {!view && !error ? (
              <VStack gap={4}>
                <Skeleton height="8rem" />
                <Skeleton height="10rem" />
              </VStack>
            ) : view && info ? (
              <>
                <VStack gap={3}>
                  <Heading level={2}>Daten</Heading>
                  <Card padding={4}>
                    <VStack gap={3}>
                      <VStack gap={1}>
                        <Text>{`${info.labels} Clips mit Entscheid oder Zahlen (${info.liked} gemocht, ${info.not_liked} nicht) aus ${info.jobs} Videos`}</Text>
                        <Text>{`${info.posts} Posts, ${info.posts_with_views} mit Zahlen`}</Text>
                        <Text>{`${info.trims} eigene Clip-Zeiten, ${info.edits} Editor-Änderungen`}</Text>
                      </VStack>
                      <ProgressBar
                        label="Fortschritt bis zu den Score-Vorschlägen"
                        isLabelHidden
                        value={Math.min(info.labels, info.min_labels)}
                        max={info.min_labels || 1}
                        variant={info.labels >= info.min_labels && info.jobs >= info.min_jobs ? 'success' : 'accent'}
                      />
                      <Text type="supporting" color="secondary">
                        {`Für Score-Vorschläge: ${info.labels}/${info.min_labels} Clips aus mindestens ${info.min_jobs} Videos`}
                      </Text>
                    </VStack>
                  </Card>
                </VStack>

                <VStack gap={3}>
                  <Heading level={2}>{`Vorschläge (${view.suggestions.length})`}</Heading>
                  {view.suggestions.length ? (
                    <Card padding={0}>
                      <List density="balanced">
                        {view.suggestions.map(s => (
                          <ListItem
                            key={s.key}
                            label={s.title}
                            description={
                              <VStack gap={1}>
                                <Text type="supporting" color="secondary">
                                  {s.why}
                                </Text>
                                <HStack gap={2} vAlign="center" wrap="wrap">
                                  <Text type="supporting" weight="medium">
                                    {`${show(s.current)} → ${show(s.proposed)}`}
                                  </Text>
                                  {s.is_applied && <Badge variant="success" label="Aktiv" />}
                                </HStack>
                              </VStack>
                            }
                            endContent={
                              s.is_applied ? (
                                <Button
                                  label="Zurücksetzen"
                                  variant="secondary"
                                  size="sm"
                                  isLoading={busyKey === s.key}
                                  isDisabled={!!busyKey && busyKey !== s.key}
                                  onClick={() => void run(s.key, () => resetLearn([s.key]))}
                                />
                              ) : (
                                <Button
                                  label="Übernehmen"
                                  size="sm"
                                  isLoading={busyKey === s.key}
                                  isDisabled={!!busyKey && busyKey !== s.key}
                                  onClick={() => void run(s.key, () => applyLearn([s.key]))}
                                />
                              )
                            }
                          />
                        ))}
                      </List>
                    </Card>
                  ) : (
                    <Card padding={8}>
                      <EmptyState
                        icon={<Icon icon={AcademicCapIcon} size="lg" color="secondary" />}
                        title="Noch keine Vorschläge."
                        description="Je mehr Clips du in der Prüfliste annimmst, ablehnst oder postest, desto mehr lernt ClipForge."
                      />
                    </Card>
                  )}
                </VStack>

                {applied.length > 0 && (
                  <VStack gap={3}>
                    <HStack gap={2} vAlign="center" wrap="wrap">
                      <StackItem size="fill">
                        <Heading level={2}>{`Aktive Änderungen (${applied.length})`}</Heading>
                      </StackItem>
                      <Button
                        label="Alles zurücksetzen"
                        variant="secondary"
                        size="sm"
                        isLoading={busyKey === '*'}
                        isDisabled={!!busyKey && busyKey !== '*'}
                        onClick={() => void run('*', () => resetLearn())}
                      />
                    </HStack>
                    <Card padding={0}>
                      <List density="balanced">
                        {applied.map(([key, a]) => (
                          <ListItem
                            key={key}
                            label={key}
                            description={
                              <Text type="supporting" color="secondary">
                                {`${show(a.value)} · Standard: ${show(a.default)}`}
                              </Text>
                            }
                            endContent={
                              <Button
                                label="Zurücksetzen"
                                variant="secondary"
                                size="sm"
                                isLoading={busyKey === key}
                                isDisabled={!!busyKey && busyKey !== key}
                                onClick={() => void run(key, () => resetLearn([key]))}
                              />
                            }
                          />
                        ))}
                      </List>
                    </Card>
                  </VStack>
                )}
              </>
            ) : null}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
