<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/** Ilk uc tablo Poem Translator 5.5.0 semasinin aynisidir; arsiv numaralariyla birlikte aktarilir. */
return new class extends Migration
{
    public function up(): void
    {
        Schema::create('wp_agfo_ptr_poems', function (Blueprint $t) {
            $t->id();
            $t->string('owner_token', 40)->default('');
            $t->string('title', 190)->default('');
            $t->string('lang', 40)->default('');
            $t->string('vezin', 20)->default('serbest');
            $t->string('aruz_pattern', 60)->default('');
            $t->longText('idea')->nullable();
            $t->longText('settings')->nullable();
            $t->longText('chat')->nullable();
            $t->unsignedInteger('current_version')->default(0);
            $t->dateTime('created_at');
            $t->dateTime('updated_at')->index();
        });
        Schema::create('wp_agfo_ptr_poem_versions', function (Blueprint $t) {
            $t->id();
            $t->unsignedBigInteger('poem_id')->default(0);
            $t->unsignedInteger('version_no')->default(1);
            $t->longText('body')->nullable();
            $t->string('source', 20)->default('manual');
            $t->string('note', 250)->default('');
            $t->unsignedInteger('line_count')->default(0);
            $t->dateTime('created_at');
            $t->unique(['poem_id', 'version_no']);
        });
        Schema::create('wp_agfo_ptr_repertoire', function (Blueprint $t) {
            $t->id();
            $t->string('title', 190)->default('');
            $t->string('src_lang', 40)->default('');
            $t->string('tgt_lang', 40)->default('');
            $t->string('mode', 20)->default('translate');
            $t->longText('settings')->nullable();
            $t->longText('poem')->nullable();
            $t->longText('data')->nullable();
            $t->dateTime('created_at')->index();
            $t->dateTime('updated_at');
        });
        Schema::create('siir_isler', function (Blueprint $t) {
            $t->id();
            $t->string('op', 20);
            $t->string('state', 10);
            $t->longText('payload');
            $t->longText('result')->nullable();
            $t->string('error', 1000)->default('');
            $t->timestamps();
        });
    }

    public function down(): void
    {
        foreach (['siir_isler', 'wp_agfo_ptr_repertoire', 'wp_agfo_ptr_poem_versions', 'wp_agfo_ptr_poems'] as $t) {
            Schema::dropIfExists($t);
        }
    }
};
