<?php

namespace App\Console\Commands;

use App\Support\Settings;
use App\Support\WpEngine;
use Illuminate\Console\Command;

class WpccKey extends Command
{
    protected $signature = 'agfo:wpcc-key';

    protected $description = 'WP Control Center anahtarini standart girdiden okur ve sifreli saklar';

    public function handle(): int
    {
        $key = trim((string) stream_get_contents(STDIN));
        if (strlen($key) < 40) {
            $this->error('anahtar gecersiz');

            return self::FAILURE;
        }
        Settings::putSecret(WpEngine::KEY, $key);
        $this->info('kaydedildi');

        return self::SUCCESS;
    }
}
