<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('ai_keys', function (Blueprint $table) {
            $table->string('code', 40)->primary();
            $table->text('secret');
            $table->string('addr', 300)->default('');
            $table->string('addr_in', 300)->default('');
            $table->timestamps();
        });
        Schema::create('ai_key_sites', function (Blueprint $table) {
            $table->string('id', 10)->primary();
            $table->string('host', 190)->index();
            $table->char('hash', 64);
            $table->text('notify');
            $table->string('status', 10)->default('active');
            $table->string('rev', 32)->default('');
            $table->string('version', 20)->default('');
            $table->boolean('inside')->default(false);
            $table->timestamp('seen_at')->nullable();
            $table->string('error', 300)->default('');
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('ai_keys');
        Schema::dropIfExists('ai_key_sites');
    }
};
