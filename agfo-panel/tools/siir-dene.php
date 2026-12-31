<?php
$T=getenv('T'); $R='/home/panel.agfo.tr/public_html';
require $R.'/vendor/autoload.php';
foreach(['Support/Siir/SiirYanit','Support/Siir/SiirMotor','Filament/Concerns/SiirIsi','Filament/Pages/PoemArchive','Filament/Pages/PoemGenerate','Filament/Pages/PoemTranslate','Console/Commands/SiirCommand'] as $f) require "$T/app/$f.php";
$app=require $R.'/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
config(['database.connections.mem'=>['driver'=>'sqlite','database'=>':memory:','prefix'=>''],'cache.default'=>'array','session.driver'=>'array','view.compiled'=>"$T/v",'logging.default'=>'null']);
use Illuminate\Support\Facades\{DB,Http};
use App\Support\Siir\SiirMotor as M;
$user=App\Models\User::query()->first();
$keys=DB::table('ai_keys')->get()->map(fn($r)=>(array)$r)->all(); $set=DB::table('agfo_settings')->get()->map(fn($r)=>(array)$r)->all();
DB::setDefaultConnection('mem');
foreach(['2026_12_04_000001_create_agfo_settings_table','2026_12_26_000001_create_ai_keys_tables'] as $m)(require "$R/database/migrations/$m.php")->up();
(require "$T/database/migrations/2026_12_31_000001_create_siir_tables.php")->up();
foreach($keys as $r)DB::table('ai_keys')->insert($r); foreach($set as $r)DB::table('agfo_settings')->insert($r);
echo 'php ',PHP_VERSION,' model ',App\Support\AiClient::defaultModel(),"\n";
$code=M::convert(file_get_contents("$T/motor-kaynak.php")); $app->useStoragePath("$T/depo"); @mkdir("$T/depo/app/siir",0700,true); file_put_contents(M::path(),$code);
$d=json_decode(file_get_contents("$T/arsiv.json"),true);
foreach($d as $t=>$rows){foreach($rows as $r)DB::table($t)->insert($r); echo $t,' ',count($rows),"\n";}
$n=0;Http::preventStrayRequests();
Http::fake(function($q)use(&$n){$n++;$in=json_encode($q->data(),JSON_UNESCAPED_UNICODE);$i=(string)($q['instructions']??'');
 if(str_contains($i,'literary dramaturg'))$t=json_encode(['central_claim'=>'Deniz bekler','speaker_situation'=>'kiyida','story_arc'=>['a','b','c'],'image_roles'=>[],'line_jobs'=>['x','y'],'rhyme_strategy'=>'aabb','ending_preparation'=>'z']);
 elseif(str_contains($i,'master poet and songwriter'))$t="Denizin sesi gelir uzaktan\nBir kuş geçer akşam olurken\nSöz düşer dalgın dudaktan\nGün biter ışık solurken";
 elseif(str_contains($i,'award-level'))$t='{"mode":"translate","rhyme_scheme":"ABAB","lines":["The sea is calling","A bird goes by"]}';
 elseif(str_contains($i,'You are a senior poetry editor'))$t='{"reply":"Ilk dizeyi degistirdim","result_summary":"s","patches":[{"line":1,"text":"Yeni bir dize"}],"note":"n"}';
 elseif(str_contains($i,'adversarial senior'))$t=json_encode(['quality'=>array_fill_keys(['narrative_claim','causal_progression','image_function','natural_language','rhyme_integrity','form_integrity'],9),'defects'=>[],'self_check'=>array_fill_keys(['one_claim','story_progresses','images_have_roles','no_concept_catalog','ending_prepared','living_language','rhyme_not_driving_meaning','form_verified','publication_ready'],true)+['confidence'=>0.9]]);
 else $t='{"status":"passed","lines":[],"quality":{"overall":9.2},"scores":{},"defects":[],"self_check":{}}';
 return Http::response(['status'=>'completed','output'=>[['type'=>'message','content'=>[['type'=>'output_text','text'=>$t]]]],'usage'=>['input_tokens'=>1,'output_tokens'=>1]]);});
$l=M::run('archive_list')['items']; $ok=0; foreach($l as $p)$ok+=M::run('archive_get',['poem_id'=>$p['id']])['body']!==''?1:0; echo "arsiv $ok/",count($l),"\n";
echo 'arama ',count(M::run('archive_list',['search'=>"o'%"])['items']),"\n";
foreach([['vezin'=>'serbest'],['vezin'=>'hece','meter'=>'8'],['vezin'=>'aruz','aruz_pattern'=>'failatun3']] as $o){ try{$g=M::run('generate',['idea'=>"Deniz ve 'aksam'"]+$o);echo $o['vezin'],' ',strlen($g['poem']),' ',$g['generation_review']['status'],' kayit=',var_export($g['archive']['saved'],true),' sapma=',count($g['meter']['violations']),'/',count($g['aruz']['violations']),"\n";}catch(Throwable $e){echo $o['vezin'],' HATA ',$e->getMessage(),' ',basename($e->getFile()),':',$e->getLine(),"\n";} }
$t=M::run('translate',['poem'=>"Deniz cagirir\nBir kus gecer",'src_lang'=>'Türkçe','tgt_lang'=>'English']); echo 'ceviri ',count($t['lines']),"\n";
$c=M::run('chat',['poem_id'=>$l[0]['id'],'message'=>'ilk dizeyi degistir']); echo 'sohbet ',$c['reply'],"\n";
echo "ai istegi $n\n";
$id=DB::table('siir_isler')->insertGetId(['op'=>'translate','state'=>'queued','payload'=>json_encode(['poem'=>"Deniz\nKus",'src_lang'=>'Türkçe','tgt_lang'=>'English']),'created_at'=>now(),'updated_at'=>now()]);
echo 'is ',var_export(M::work($id),true),' ',M::job($id,'translate')['state'],"\n";
$g2=DB::table('siir_isler')->insertGetId(['op'=>'generate','state'=>'queued','payload'=>'{}','created_at'=>now(),'updated_at'=>now()]);
/* ekranlar */
app('view')->getFinder()->prependLocation("$T/resources/views");
@mkdir("$T/v"); auth()->login($user); Filament\Facades\Filament::setCurrentPanel(Filament\Facades\Filament::getPanel('admin'));
app('view')->share('errors',new Illuminate\Support\ViewErrorBag);
foreach(['PoemArchive'=>['poemId'=>(int)$l[0]['id']],'PoemGenerate'=>['jobId'=>$g2],'PoemTranslate'=>['jobId'=>$id]] as $p=>$a){ try{ $h=app('livewire')->mount('App\\Filament\\Pages\\'.$p,$a); file_put_contents("$T/$p.html",$h); echo $p,' html ',strlen($h),' ',str_contains($h,'The sea')?'ceviri var':'',' ',str_contains($h,'motoru kurulu değil')?'(motor yok gorunumu)':'',"\n"; }catch(Throwable $e){echo $p,' HATA ',$e->getMessage(),' ',basename($e->getFile()),':',$e->getLine(),"\n";} }
