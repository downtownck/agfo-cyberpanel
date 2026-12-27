import json,urllib.request,urllib.parse,time,os,sys
UA={'User-Agent':'halalmark.com image import'}
L='''helal-haram-supheli|Food-healthy-vegetables-potatoes (23958160949).jpg|Pixel.la|Pazar tezgâhında sebzeler
helal-ve-tayyib|Fresh Vegetable Produce (Unsplash).jpg|Sven Scheuermeier|Taze domates, havuç ve kabak
istihale-ve-istihlak|Future wine on vine (Unsplash).png|Bill Williams|Asmada üzüm salkımları
helal-kesim-sartlari|Dont stare...only sheep dogs stare.. (22868960199).jpg|Bernard Spragg|Çayırda koyun ve kuzusu
bayiltma-ve-helal-kesim|Cattle grazing on rangeland near Jordan Valley, Oregon on 13 September 2023 - 20230913-FPAC-KLS-0015 EDIT.jpg|USDA|Merada bir sığır
makineyle-tavuk-kesimi|Baby chickens in a grower broiler house. (25018838441).jpg|USDA NRCS Texas|Kümeste etlik piliçler
deniz-urunleri-mezhepler|Cooked mussels.jpg|PookieFugglestein|Bir kâsede pişmiş midye
et-urunlerinde-tur-tespiti|Pipetting (1).jpg|Diane A. Reid|Laboratuvarda pipetle numune hazırlama
jelatin|Shameless Snacks gummy bears.jpg|Mx. Granger|Kırmızı jöle şekerler
e-kodlari|Ferrara-Candy-Jujubes.jpg|Evan-Amos|Renkli şekerlemeler
e471-emulgator|Vkusvill, sliced wheat-rye tartine bread 02.jpg|Retired electrician|Dilimlenmiş ekmek
karmin-e120|Gedroogde luizenvrouwtjes.jpg|Sprinky|Kurutulmuş kırmız böcekleri
peynir-mayasi|Cut wheels of cheese (Unsplash).jpg|Alexander Maasch|Kesilmiş peynir tekerlekleri
gidada-alkol|Halffullorhalfempty.jpg|LuciaSofo|Bardakta portakal suyu
capraz-bulasma|Kitchenwhitehouse.jpg|Samantha Appleton|Profesyonel mutfakta hazırlık tezgâhı
helal-depolama-ve-tasima|Pallets for Gustav.jpg|Jacinta Quesada, FEMA|Depoda paletli ürünler
oic-smiic-standartlari|On the Shelf (Unsplash).jpg|Jonathan Simcoe|Raflarda ciltli kitaplar
turkiyede-helal-akreditasyon|Historical peninsula and modern skyline of Istanbul.jpg|Hunanuk|İstanbul'da tarihi yarımada
helal-belgesi-dogrulama|Stempelkarussel.JPG|Carl Steinbeisser|Askıda damgalar
endonezya-helal-zorunlulugu|Bundaranhi.jpg|Hkurniawan|Cakarta'da Hotel Indonesia meydanı
malezya-ve-korfez-standartlari|Kuala Lumpur Skyline at dusk.jpg|Zukiman Mohamad|Gün batımında Kuala Lumpur
helal-kozmetik|Makeup-brush-tips.jpg|Sarah Pflug|Makyaj fırçaları
kultur-eti|Petri Dish (NIH BioArt 404).png|Ryan Kissinger, NIAID|Petri kabı çizimi
vegan-ve-helal|Mixture of beans (small red, cannellini, pinto, roman, red kidney, black), peas (blackeye, yellow split), and pardina lentils 8.jpg|Bean appreciator|Karışık bakliyat
helal-turizm|Beach-turkey.JPG|Osm agha|Türkiye'de bir sahil'''.split('\n')
D=sys.argv[1]; out=[]
for l in L:
    s,t,a,alt=l.split('|')
    q=urllib.parse.urlencode({'action':'query','format':'json','titles':'File:'+t,'prop':'imageinfo','iiprop':'url|size|extmetadata','iiurlwidth':1920 if s=='helal-haram-supheli' else 1280})
    i=list(json.load(urllib.request.urlopen(urllib.request.Request('https://commons.wikimedia.org/w/api.php?'+q,headers=UA),timeout=25))['query']['pages'].values())[0]['imageinfo'][0]
    lic=i['extmetadata']['LicenseShortName']['value']; assert lic in('CC0','Public domain'),(t,lic)
    u=i['thumburl']; ext=os.path.splitext(urllib.parse.urlparse(u).path)[1].lower(); f=s+ext
    if not os.path.exists(D+'/'+f):
        for k in range(3):
            try: open(D+'/'+f,'wb').write(urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=40).read()); break
            except Exception as e: print(s,e); time.sleep(4)
        time.sleep(.6)
    out.append({'slug':s,'file':f,'author':a,'alt':alt,'lic':'CC0' if lic=='CC0' else 'kamu malı','src':i['descriptionurl'],'title':t})
json.dump(out,open(D+'/gorsel.json','w'),ensure_ascii=False); print(len(out),sum(os.path.getsize(D+'/'+o['file']) for o in out)//1024,'KB')
