#!/bin/bash
# AGFO Panel: siir ekranlari cemalkara.com'a baglanmaz, panelin kendi motoruyla calisir.
ana() {
set -u
H=f98b094a4dbc92dc6817048b0f881e8f148ce543
SUM=b8127f22b36dd28af0cfd5395fb8d1ba1556aadfb170ba71dc2aed373af4cda9
P=/home/panel.agfo.tr/public_html; U=panel4877; PHP=/usr/local/lsws/lsphp84/bin/php
Y=/root/siir-yedek-20261231; T=$(mktemp -d /root/siir-kur.XXXX) || exit 1
NEW="app/Console/Commands/SiirCommand.php app/Filament/Concerns/SiirIsi.php app/Support/Siir/SiirMotor.php app/Support/Siir/SiirYanit.php app/Support/Siir/uyum.php database/migrations/2026_12_31_000001_create_siir_tables.php"
MOD="app/Filament/Pages/PoemArchive.php app/Filament/Pages/PoemGenerate.php app/Filament/Pages/PoemTranslate.php resources/views/filament/pages/poem-archive.blade.php resources/views/filament/pages/poem-generate.blade.php resources/views/filament/pages/poem-translate.blade.php"
DEL="app/Filament/Pages/PoemConnection.php app/Support/PoemTranslator.php resources/views/filament/pages/poem-connection.blade.php"
MIG=database/migrations/2026_12_31_000001_create_siir_tables.php
art() { ( cd $P && sudo -u $U $PHP artisan "$@" ); }
onbellek() { rm -rf $P/bootstrap/cache/filament; art optimize:clear >/dev/null 2>&1; art optimize >/dev/null && art filament:optimize >/dev/null; }
hz() { bash /root/hz.sh 2>/dev/null | sed -n '/^==BAS$/,$p' | tail -n +2; }
kod() { curl -s -o /dev/null -m 30 -w '%{http_code}' --resolve panel.agfo.tr:443:127.0.0.1 https://panel.agfo.tr/$1; }
KURULDU=0
geri() {
  echo "HATA: $1"
  if [ $KURULDU = 1 ]; then
    art migrate:rollback --force --path=$MIG >/dev/null 2>&1
    rm -rf $P/bootstrap/cache/filament; for f in $NEW; do rm -f $P/$f; done; rmdir $P/app/Support/Siir 2>/dev/null
    rm -rf $P/storage/app/siir; for f in $MOD $DEL; do install -o $U -g $U -m 644 $Y/$f $P/$f; done; onbellek; echo "eski haline dondu, giris sayfasi $(kod admin/login)"
  fi
  rm -rf "$T"; exit 1
}

echo "1 hazirlik"
curl -fsSL https://codeload.github.com/downtownck/agfo-cyberpanel/tar.gz/$H | tar xz -C $T --strip-components=3 --wildcards '*/agfo-panel/overlay/*' || geri "indirilemedi"
[ "$(cd $T && sha256sum $NEW $MOD | sort | sha256sum | cut -d' ' -f1)" = $SUM ] || geri "dosya ozeti tutmadi"
echo 'echo; echo ==BAS; cat /home/cemalkara.com/public_html/wp-content/plugins/agfo-poem-translator/agfo-poem-translator.php' | hz > $T/motor.txt
[ "$(md5sum < $T/motor.txt | cut -d' ' -f1)" = e71d75b7767ed5d5ad61c453fc7d8bc6 ] || geri "motor kaynagi farkli"
cat > $T/al.txt <<'EOS'
echo; echo ==BAS
sudo -u cemal9758 /usr/local/lsws/lsphp83/bin/php /usr/local/bin/wp eval-file - --path=/home/cemalkara.com/public_html --skip-plugins --skip-themes <<'EOP'
<?php global $wpdb; $o=[]; foreach(['wp_agfo_ptr_poems','wp_agfo_ptr_poem_versions','wp_agfo_ptr_repertoire'] as $t) $o[$t]=$wpdb->get_results("SELECT * FROM $t ORDER BY id",ARRAY_A); echo json_encode($o,JSON_UNESCAPED_UNICODE);
EOP
EOS
hz < $T/al.txt > $T/arsiv.json
SAY=$($PHP -r '$d=json_decode(stream_get_contents(STDIN),true); echo is_array($d)?implode(" ",array_map("count",$d)):"";' < $T/arsiv.json)
echo "arsiv: $SAY"; [ -n "$SAY" ] && [ "${SAY%% *}" -ge 13 ] || geri "arsiv okunamadi"

echo "2 yedek"
mkdir -p -m 700 $Y || geri "yedek klasoru"
( cd $P && cp -a --parents $MOD $DEL $Y/ ) || geri "yedek"
cp $T/arsiv.json $Y.json; chmod 600 $Y.json

echo "3 kurulum"
KURULDU=1
rm -rf $P/bootstrap/cache/filament
for f in $NEW $MOD; do install -D -o $U -g $U -m 644 $T/$f $P/$f || geri "$f"; done
chown $U:$U $P/app/Support/Siir $P/app/Filament/Concerns
for f in $DEL; do rm -f $P/$f; done
onbellek || geri "onbellek"
art migrate --force --path=$MIG || geri "tablolar"
art siir kur < $T/motor.txt || geri "motor"
[ "$(art siir aktar < $T/arsiv.json | tail -1)" = "$SAY" ] || geri "arsiv sayisi"

echo "4 sinama"
art siir dene || geri "motor sinamasi"
[ "$(kod admin/login)" = 200 ] || geri "giris sayfasi"
for s in siir-uret siir-ceviri siir-arsiv; do k=$(kod admin/$s); echo "$s $k"; case $k in 200|302|403|404) ;; *) geri "$s $k";; esac; done
art route:list 2>/dev/null | grep -c siir-baglanti | sed 's/^/eski baglanti sayfasi: /'

echo "5 Hetzner: denemeden kalan iki dosya"
cat <<'EOS' | bash /root/hz.sh 2>/dev/null | tail -1
[ "$(stat -c %s /arsiv.json 2>/dev/null)" = 0 ] && rm -f /arsiv.json
grep -q wp_agfo_ptr_poems /al.php 2>/dev/null && [ "$(stat -c %s /al.php)" -lt 400 ] && rm -f /al.php
ls /al.php /arsiv.json >/dev/null 2>&1 && echo "duruyor" || echo "silindi"
EOS
rm -rf "$T"
echo TAMAM
}
ana < /dev/null
