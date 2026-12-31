<?php

namespace App\Console\Commands;

use App\Support\Siir\SiirMotor;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;

/** Sunucudan: siir calis <no> | kur < eklenti.php | aktar < arsiv.json | say | dene. */
class SiirCommand extends Command
{
    protected $signature = 'siir {is} {deger?}';

    protected $description = 'Siir motoru';

    private const TABLES = ['wp_agfo_ptr_poems', 'wp_agfo_ptr_poem_versions', 'wp_agfo_ptr_repertoire'];

    public function handle(): int
    {
        switch ($this->argument('is')) {
            case 'calis':
                return SiirMotor::work((int) $this->argument('deger')) ? 0 : 1;
            case 'kur':
                $code = SiirMotor::convert((string) stream_get_contents(STDIN));
                @mkdir(dirname(SiirMotor::path()), 0750, true);
                file_put_contents(SiirMotor::path(), $code, LOCK_EX);
                break;
            case 'aktar': // yalniz bos arsive; numaralar korunur
                $d = (array) json_decode((string) stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
                DB::transaction(function () use ($d): void {
                    foreach (self::TABLES as $t) {
                        if (DB::table($t)->exists()) {
                            throw new \RuntimeException($t.' bos degil');
                        }
                        foreach ($d[$t] as $row) {
                            DB::table($t)->insert($row);
                        }
                    }
                });
                // no break
            case 'say':
                $this->line(implode(' ', array_map(fn (string $t): string => (string) DB::table($t)->count(), self::TABLES)));
                break;
            case 'dene': // ucretsiz: AI kullanmaz
                $items = SiirMotor::run('archive_list')['items'];
                $n = 0;
                foreach ($items as $it) {
                    $n += SiirMotor::run('archive_get', ['poem_id' => $it['id']])['body'] !== '' ? 1 : 0;
                }
                // Arka plan yolu: olmayan siire sohbet, AI'ya gitmeden "bulunamadi" ile biter.
                $id = SiirMotor::start('chat', ['poem_id' => 999999999, 'message' => 'deneme']);
                for ($i = 0; $i < 20 && ! ($error = (string) DB::table('siir_isler')->where('id', $id)->value('error')); $i++) {
                    sleep(1);
                }
                DB::table('siir_isler')->where('id', $id)->delete();
                $back = str_contains($error, 'arşivden açın');
                $this->line($n.'/'.count($items).' arka plan '.($back ? 'tamam' : 'HATA '.$error));

                return $items && $n === count($items) && $back ? 0 : 1;
            default:
                return 1;
        }

        return 0;
    }
}
