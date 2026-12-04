<?php

use App\Http\Controllers\AgfoSsoController;
use Illuminate\Support\Facades\Route;

Route::get('/agfo/go', AgfoSsoController::class)->name('agfo.sso');
