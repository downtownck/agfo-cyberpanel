<?php

namespace App\Console\Commands;

use App\Http\Controllers\KayitlarController;
use App\Support\Settings;
use Illuminate\Console\Command;

class KayitlarBaglan extends Command
{
    protected $signature = 'agfo:kayitlar';

    protected $description = 'AGFO Kayitlar baglantisini standart girdiden okur ve sifreli saklar';

    public function handle(): int
    {
        $c = json_decode((string) stream_get_contents(STDIN), true);
        if (! is_array($c) || strlen((string) ($c['key'] ?? '')) < 40 || (int) ($c['port'] ?? 0) < 1024) {
            $this->error('baglanti gecersiz');

            return self::FAILURE;
        }
        Settings::putSecret(KayitlarController::KEY, (string) json_encode(['port' => (int) $c['port'], 'key' => (string) $c['key']]));
        $this->info('kaydedildi');

        return self::SUCCESS;
    }
}
