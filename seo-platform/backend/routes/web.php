<?php
use Illuminate\Support\Facades\Route;
Route::get('/', fn () => response()->json(['service' => 'Paperform Document Studio API', 'status' => 'ok']));
