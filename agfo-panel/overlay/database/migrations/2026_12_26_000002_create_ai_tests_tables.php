<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('ai_tests', function (Blueprint $table) {
            $table->id();
            $table->mediumText('prompt');
            $table->text('system')->nullable();
            $table->timestamps();
        });
        Schema::create('ai_test_results', function (Blueprint $table) {
            $table->id();
            $table->foreignId('test_id')->constrained('ai_tests')->cascadeOnDelete();
            $table->string('provider', 40);
            $table->string('model', 200);
            $table->longText('body')->nullable();
            $table->text('error')->nullable();
            $table->unsignedInteger('ms')->default(0);
            $table->unsignedInteger('tokens_in')->nullable();
            $table->unsignedInteger('tokens_out')->nullable();
            $table->decimal('cost', 12, 6)->nullable();
            $table->boolean('cut')->default(false);
            $table->string('effort', 10)->default('');
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('ai_test_results');
        Schema::dropIfExists('ai_tests');
    }
};
