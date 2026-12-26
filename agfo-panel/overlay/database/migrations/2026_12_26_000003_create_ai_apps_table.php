<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('ai_apps', function (Blueprint $table) {
            $table->string('id', 10)->primary();
            $table->string('name', 120);
            $table->char('hash', 64);
            $table->string('status', 10)->default('active');
            $table->unsignedInteger('calls')->default(0);
            $table->string('last_model', 240)->default('');
            $table->string('last_error', 300)->default('');
            $table->timestamp('seen_at')->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('ai_apps');
    }
};
