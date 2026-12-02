// Speicher: where ClipForge keeps its files (PC, Google Drive, models) and how much space they take.
// Page frame like LearnPage (header with divider, padded content, stacked sections).
import {useCallback, useEffect, useState} from 'react';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {Layout, LayoutContent, LayoutHeader} from '@astryxdesign/core/Layout';
import {List, ListItem} from '@astryxdesign/core/List';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {HStack, StackItem, VStack} from '@astryxdesign/core/Stack';
import {Heading, Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {errorText, getStorageUsage, openStorageFolder, type StorageDisk, type StorageUsage} from '../lib/api';
import {fmtBytes, fmtPercent} from '../lib/format';
import {useDocumentTitle} from '../lib/router';

function DiskCard({disk}: {disk: StorageDisk}) {
  const cloud = disk.kind === 'cloud';
  const title = cloud ? `In der Cloud (${disk.root})` : `Auf dem PC (${disk.root})`;
  return (
    <Card>
      <VStack gap={3}>
        <HStack gap={2} vAlign="center" wrap="wrap">
          <StackItem size="fill">
            <Heading level={3}>{title}</Heading>
          </StackItem>
          <Badge variant={cloud ? 'blue' : 'neutral'} label={cloud ? 'Google Drive' : 'Lokal'} />
        </HStack>
        <Text type="large" weight="semibold">
          {disk.total
            ? `ClipForge belegt ${fmtBytes(disk.clipforge)} = ${fmtPercent(disk.clipforge, disk.total)}`
            : `ClipForge belegt ${fmtBytes(disk.clipforge)}`}
        </Text>
        {disk.total ? (
          <>
            <ProgressBar
              label={`Anteil von ClipForge an ${disk.root}`}
              isLabelHidden
              value={disk.clipforge}
              max={disk.total}
              marks={disk.used != null ? [{value: disk.used, label: 'Total belegt'}] : undefined}
            />
            <Text type="supporting">
              {disk.used != null
                ? `Total belegt ${fmtBytes(disk.used)} (${fmtPercent(disk.used, disk.total)}) · frei ${fmtBytes(disk.free ?? 0)} von ${fmtBytes(disk.total)}`
                : `Frei ${fmtBytes(disk.free ?? 0)} von ${fmtBytes(disk.total)}`}
            </Text>
          </>
        ) : (
          <Text type="supporting">
            Die Grösse deines Google-Speichers ist unbekannt. Trag sie in config/local.toml ein ([pipeline] "usage.storage_quota_gb" = 15), dann siehst du auch die Prozente.
          </Text>
        )}
      </VStack>
    </Card>
  );
}

export function StoragePage() {
  const showToast = useToast();
  const [view, setView] = useState<StorageUsage | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useDocumentTitle('Speicher – ClipForge');

  const load = useCallback(async (fresh = false) => {
    setBusy(true);
    try {
      setView(await getStorageUsage(fresh));
      setError('');
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const open = async (path: string) => {
    try {
      await openStorageFolder(path);
    } catch (e) {
      showToast({type: 'error', body: errorText(e)});
    }
  };

  const total = view ? view.total_local + view.total_cloud : 0;

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={6}>
          <HStack gap={4} vAlign="center" wrap="wrap">
            <StackItem size="fill">
              <VStack gap={1}>
                <Heading level={1}>Speicher</Heading>
                <Text color="secondary">
                  Wo ClipForge seine Dateien ablegt und wie viel Platz sie brauchen, auf dem PC und in Google Drive.
                </Text>
              </VStack>
            </StackItem>
            <Button label="Neu messen" variant="secondary" isLoading={busy} onClick={() => void load(true)} />
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent role="main" padding={6}>
          <VStack gap={8}>
            {error && <Banner status="error" title="Der Speicher konnte nicht gemessen werden." description={error} />}
            {!view && !error ? (
              <VStack gap={4}>
                <Skeleton height="8rem" />
                <Skeleton height="16rem" />
              </VStack>
            ) : view ? (
              <>
                <VStack gap={3}>
                  <Heading level={2}>Übersicht</Heading>
                  <Grid columns={{minWidth: 320}} gap={4}>
                    {view.disks.map(d => (
                      <DiskCard key={d.root + d.kind} disk={d} />
                    ))}
                  </Grid>
                  <Text type="supporting">
                    {`Zusammen ${fmtBytes(total)}: ${fmtBytes(view.total_local)} auf dem PC, ${fmtBytes(view.total_cloud)} in der Cloud. Gemessen ${new Date(view.measured_at * 1000).toLocaleTimeString('de-CH', {hour: '2-digit', minute: '2-digit'})}.`}
                  </Text>
                </VStack>

                <VStack gap={3}>
                  <Heading level={2}>Orte</Heading>
                  <Card padding={0}>
                    <List density="balanced">
                      {view.locations.map(loc => (
                        <ListItem
                          key={loc.id}
                          label={loc.label}
                          description={
                            <VStack gap={2}>
                              <Text type="code" color="secondary">
                                {loc.path}
                              </Text>
                              <Text type="supporting">{loc.note}</Text>
                              <ProgressBar
                                label={`Anteil von ${loc.label}`}
                                isLabelHidden
                                value={loc.bytes}
                                max={total || 1}
                                variant={loc.kind === 'cloud' ? 'success' : 'accent'}
                              />
                              {loc.parts.length > 0 && (
                                <VStack gap={1}>
                                  {loc.parts.map(p => (
                                    <HStack key={p.label + p.path} gap={2} vAlign="center">
                                      <StackItem size="fill">
                                        <Text type="supporting">{p.label}</Text>
                                      </StackItem>
                                      <Text type="supporting" weight="medium">
                                        {fmtBytes(p.bytes)}
                                      </Text>
                                    </HStack>
                                  ))}
                                </VStack>
                              )}
                            </VStack>
                          }
                          endContent={
                            <VStack gap={2} hAlign="end">
                              <HStack gap={2} vAlign="center">
                                <Badge
                                  variant={loc.kind === 'cloud' ? 'blue' : 'neutral'}
                                  label={loc.kind === 'cloud' ? `Cloud ${loc.disk ?? ''}` : `PC ${loc.disk ?? ''}`}
                                />
                                <Text weight="semibold">{fmtBytes(loc.bytes)}</Text>
                              </HStack>
                              <Text type="supporting">{`${fmtPercent(loc.bytes, total)} von ClipForge`}</Text>
                              {loc.ready !== false && (
                                <Button
                                  label="Ordner öffnen"
                                  variant="secondary"
                                  size="sm"
                                  onClick={() => void open(loc.path)}
                                />
                              )}
                            </VStack>
                          }
                        />
                      ))}
                    </List>
                  </Card>
                </VStack>
              </>
            ) : null}
          </VStack>
        </LayoutContent>
      }
    />
  );
}
