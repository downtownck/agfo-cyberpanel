<?php

use App\Http\Controllers\AgfoSsoController;
use Illuminate\Support\Facades\Route;

Route::get('/agfo/go', AgfoSsoController::class)->name('agfo.sso');

// Eski adresler: hepsi Eklentiler ekraninda birlesti.
Route::redirect('/admin/wordpress/guncellemeler', '/admin/wordpress/eklentiler?liste=updates');
Route::redirect('/admin/wordpress/ana-siteler', '/admin/wordpress/eklentiler?liste=main');
Route::redirect('/admin/wordpress/eklenti-temizligi', '/admin/wordpress/eklentiler?liste=all');
