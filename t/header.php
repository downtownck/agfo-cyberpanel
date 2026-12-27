<?php if ( ! defined( 'ABSPATH' ) ) { exit; } ?>
<!DOCTYPE html>
<html <?php language_attributes(); ?>>
<head>
<meta charset="<?php bloginfo( 'charset' ); ?>">
<meta name="viewport" content="width=device-width, initial-scale=1">
<?php wp_head(); ?>
</head>
<body <?php body_class(); ?>>
<?php wp_body_open(); ?>
<header class="ust"><div>
<a class="marka" href="<?php echo esc_url( home_url( '/' ) ); ?>"><?php halalmark_star(); ?><?php bloginfo( 'name' ); ?></a>
<nav aria-label="Ana menü"><a class="ana" href="<?php echo esc_url( halalmark_list_url() ); ?>">Makaleler</a><a href="/#kritik-noktalar">Kritik noktalar</a><a href="/#zincir">Zincir</a><a href="/#standartlar">Standartlar</a><a href="/#sorular">Sorular</a></nav>
</div></header>
