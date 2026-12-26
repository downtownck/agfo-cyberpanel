<?php

use App\Http\Controllers\AgfoSsoController;
use Illuminate\Support\Facades\Route;

Route::get('/agfo/go', AgfoSsoController::class)->name('agfo.sso');

// Ek ekranlar (ayri paket).
if (is_file(__DIR__.'/dc.php')) {
    require __DIR__.'/dc.php';
}

// Eski adresler: hepsi Eklentiler ekraninda birlesti.
Route::redirect('/admin/wordpress/guncellemeler', '/admin/wordpress/eklentiler?liste=updates');
Route::redirect('/admin/wordpress/ana-siteler', '/admin/wordpress/eklentiler?liste=main');
Route::redirect('/admin/wordpress/eklenti-temizligi', '/admin/wordpress/eklentiler?liste=all');
