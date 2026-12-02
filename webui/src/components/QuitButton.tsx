// "Beenden" at the bottom of the side navigation: stops the ClipForge server (POST /api/shutdown).
// Asks first; while a task runs it says which one (it continues at its last stage on the next start).
import {useState} from 'react';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {useToast} from '@astryxdesign/core/Toast';
import {PowerIcon} from '@heroicons/react/24/outline';
import {ApiError, api, errorText} from '../lib/api';

export type StartInfo = {folder: string; start: string; start_anywhere: string};

export function QuitButton({onStopped}: {onStopped: (info: StartInfo) => void}) {
  const showToast = useToast();
  const [ask, setAsk] = useState<null | {busy: string | null}>(null);

  const stop = async (force: boolean) => {
    try {
      const info = await api<StartInfo>('POST', '/api/shutdown', {force});
      setAsk(null);
      onStopped(info);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setAsk({busy: e.message});
      else {
        setAsk(null);
        showToast({type: 'error', body: errorText(e)});
      }
    }
  };

  return (
    <>
      <Button
        label="ClipForge beenden"
        variant="secondary"
        size="sm"
        icon={<Icon icon={PowerIcon} />}
        width="100%"
        onClick={() => setAsk({busy: null})}
      />
      <AlertDialog
        isOpen={ask !== null}
        onOpenChange={o => !o && setAsk(null)}
        title="ClipForge beenden?"
        description={
          ask?.busy
            ? `${ask.busy}. Beim nächsten Start macht ClipForge dort weiter, wo es aufgehört hat.`
            : 'Die Prüfliste wird geschlossen. Danach siehst du, wie du ClipForge wieder startest.'
        }
        actionLabel={ask?.busy ? 'Trotzdem beenden' : 'Beenden'}
        cancelLabel="Abbrechen"
        onAction={() => void stop(!!ask?.busy)}
      />
    </>
  );
}
