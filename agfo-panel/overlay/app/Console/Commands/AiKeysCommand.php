<?php

namespace App\Console\Commands;

use App\Support\AiApps;
use App\Support\AiKeys;
use App\Support\Settings;
use Illuminate\Console\Command;

/** Sunucudan: ai-keys import|issue|notify|servers|list. Saglayici anahtari yazdirmaz. */
class AiKeysCommand extends Command
{
    protected $signature = 'ai-keys {is} {deger?} {--home=}';

    protected $description = 'AI anahtar merkezi';

    public function handle(): int
    {
        $v = (string) $this->argument('deger');
        switch ($this->argument('is')) {
            case 'import': // site anahtari standart girdiden
                $this->line(implode(' ', AiKeys::import($v, trim((string) fgets(STDIN)), (string) $this->option('home'))));
                break;
            case 'issue': // yalniz baglanti betigi icin
                $this->line(AiKeys::issue($v));
                break;
            case 'app': // uygulama anahtari; yalniz baglanti betigi icin
                $this->line(AiApps::issue($v));
                break;
            case 'notify':
                foreach (AiKeys::notify($v !== '' ? [$v] : null) as $host => $r) {
                    $this->line($host.' '.$r);
                }
                break;
            case 'servers':
                Settings::put('ai_keys.servers', $v);
                break;
            case 'list':
                foreach (AiKeys::keys() as $k) {
                    $this->line($k['code'].' '.($k['secret'] !== '' ? 'var' : 'OKUNAMIYOR').' '.$k['addr'].' '.$k['addr_in']);
                }
                foreach (AiKeys::sites() as $s) {
                    $this->line($s['host'].' '.$s['status'].' '.$s['seen_at'].' '.($s['current'] ? 'guncel' : 'eski').' '.$s['error']);
                }
                break;
            default:
                return 1;
        }

        return 0;
    }
}
