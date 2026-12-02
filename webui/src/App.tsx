// App frame (from the Astryx template "shell-side-nav"): side navigation + the current page.
import {AppShell} from '@astryxdesign/core/AppShell';
import {Badge} from '@astryxdesign/core/Badge';
import {Divider} from '@astryxdesign/core/Divider';
import {Icon} from '@astryxdesign/core/Icon';
import {LinkProvider} from '@astryxdesign/core/Link';
import {NavIcon} from '@astryxdesign/core/NavIcon';
import {SideNav, SideNavHeading, SideNavItem, SideNavSection} from '@astryxdesign/core/SideNav';
import {
  AcademicCapIcon,
  CircleStackIcon,
  Cog6ToothIcon,
  FilmIcon,
  QueueListIcon,
  ScissorsIcon,
  SignalIcon,
} from '@heroicons/react/24/outline';
import {
  AcademicCapIcon as AcademicCapSolid,
  CircleStackIcon as CircleStackSolid,
  Cog6ToothIcon as Cog6ToothSolid,
  FilmIcon as FilmSolid,
  QueueListIcon as QueueListSolid,
  SignalIcon as SignalSolid,
} from '@heroicons/react/24/solid';
import {lazy, Suspense} from 'react';
import {Spinner} from '@astryxdesign/core/Spinner';
import {QueueProvider, useQueue} from './lib/queue';
import {UploadProvider} from './lib/uploads';
import {GlobalDrop} from './components/GlobalDrop';
import {QuitButton, type StartInfo} from './components/QuitButton';
import {CodeBlock} from '@astryxdesign/core/CodeBlock';
import {VStack} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {PowerIcon} from '@heroicons/react/24/outline';
import {useState} from 'react';
import {hrefLearn, hrefQueue, hrefRadar, hrefSettings, hrefStorage, hrefVideos, RouterLink, useRoute} from './lib/router';
import {VideosPage} from './pages/VideosPage';
import {ReviewPage} from './pages/ReviewPage';
import {QueuePage} from './pages/QueuePage';
import {RadarPage} from './pages/RadarPage';
import {LearnPage} from './pages/LearnPage';
import {SettingsPage} from './pages/SettingsPage';
import {StoragePage} from './pages/StoragePage';

// The editor (with JASSUB glue, sliders, templates) is only loaded when someone opens it.
const EditorPage = lazy(() => import('./pages/editor/EditorPage').then(m => ({default: m.EditorPage})));

function Nav({onStopped}: {onStopped: (info: StartInfo) => void}) {
  const route = useRoute();
  const q = useQueue();
  const open = q.counts.running + q.counts.waiting;
  const paused = !!q.data?.paused;
  return (
    <SideNav
      collapsible
      resizable={{defaultWidth: 248, minWidth: 200, maxWidth: 360, autoSaveId: 'cf-nav'}}
      footer={<QuitButton onStopped={onStopped} />}
      header={
        <SideNavHeading
          heading="ClipForge"
          subheading="Clips aus langen Videos"
          icon={<NavIcon icon={<Icon icon={ScissorsIcon} size="sm" />} />}
          headingHref={hrefVideos()}
        />
      }>
      <SideNavSection title="Menü" isHeaderHidden>
        <SideNavItem
          label="Videos"
          icon={FilmIcon}
          selectedIcon={FilmSolid}
          href={hrefVideos()}
          isSelected={route.page === 'videos' || route.page === 'job' || route.page === 'editor'}
        />
        <SideNavItem
          label="Warteschlange"
          icon={QueueListIcon}
          selectedIcon={QueueListSolid}
          href={hrefQueue()}
          isSelected={route.page === 'queue'}
          endContent={
            open || paused ? (
              <Badge
                variant={paused ? 'warning' : q.counts.running ? 'info' : 'neutral'}
                label={paused ? `${open} · Pause` : String(open)}
              />
            ) : undefined
          }
        />
        <SideNavItem
          label="Trend-Radar"
          icon={SignalIcon}
          selectedIcon={SignalSolid}
          href={hrefRadar()}
          isSelected={route.page === 'radar'}
        />
        <SideNavItem
          label="Gelernt"
          icon={AcademicCapIcon}
          selectedIcon={AcademicCapSolid}
          href={hrefLearn()}
          isSelected={route.page === 'learn'}
        />
      </SideNavSection>
      <Divider />
      <SideNavSection title="System" isHeaderHidden>
        <SideNavItem
          label="Speicher"
          icon={CircleStackIcon}
          selectedIcon={CircleStackSolid}
          href={hrefStorage()}
          isSelected={route.page === 'storage'}
        />
        <SideNavItem
          label="Einstellungen"
          icon={Cog6ToothIcon}
          selectedIcon={Cog6ToothSolid}
          href={hrefSettings()}
          isSelected={route.page === 'settings'}
        />
      </SideNavSection>
    </SideNav>
  );
}

function Page() {
  const route = useRoute();
  switch (route.page) {
    case 'job':
      return <ReviewPage key={route.jobId} jobId={route.jobId} clipId={route.clipId} />;
    case 'editor':
      return (
        <Suspense fallback={<Spinner size="lg" aria-label="Editor wird geladen" />}>
          <EditorPage key={`${route.jobId}/${route.clipId}`} jobId={route.jobId} clipId={route.clipId} />
        </Suspense>
      );
    case 'queue':
      return <QueuePage />;
    case 'radar':
      return <RadarPage />;
    case 'learn':
      return <LearnPage />;
    case 'settings':
      return <SettingsPage />;
    case 'storage':
      return <StoragePage />;
    default:
      return <VideosPage />;
  }
}

export function App() {
  const [stopped, setStopped] = useState<StartInfo | null>(null);
  if (stopped) {
    return (
      <AppShell contentPadding={8}>
        <VStack gap={6} hAlign="center">
          <EmptyState
            icon={<Icon icon={PowerIcon} size="lg" color="secondary" />}
            title="ClipForge ist beendet."
            description="Du kannst dieses Fenster schliessen. So startest du ClipForge wieder in PowerShell:"
            headingLevel={1}
          />
          <VStack gap={2}>
            <Text type="supporting">Aus jedem Ordner (ein Befehl):</Text>
            <CodeBlock code={stopped.start_anywhere} language="plaintext" />
            <Text type="supporting">Oder zuerst in den ClipForge-Ordner wechseln, dann starten:</Text>
            <CodeBlock code={`cd "${stopped.folder}"
${stopped.start}`} language="plaintext" />
          </VStack>
        </VStack>
      </AppShell>
    );
  }
  return (
    <LinkProvider component={RouterLink}>
      <QueueProvider>
        <UploadProvider>
          <AppShell contentPadding={0} sideNav={<Nav onStopped={setStopped} />}>
            <Page />
          </AppShell>
          <GlobalDrop />
        </UploadProvider>
      </QueueProvider>
    </LinkProvider>
  );
}
