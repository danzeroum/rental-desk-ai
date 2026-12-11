/// Paleta Farol (D096) transposta de `app/web/static/painel.css`: mesmos valores, mesmos nomes.
///
/// Proporção do painel: base neutra na maior área, navy na estrutura (barra lateral, cabeçalhos,
/// botão principal) e terracota só como ponto focal. **A terracota nunca representa estado.**
/// Estados: verde contido (ok), ocre (alerta), carmim (erro).
library;

import 'package:material_ui/material_ui.dart';

@immutable
class FarolTokens extends ThemeExtension<FarolTokens> {
  const FarolTokens({
    required this.fundo,
    required this.superficie,
    required this.superficie2,
    required this.texto,
    required this.suave,
    required this.borda,
    required this.bordaForte,
    required this.acento,
    required this.acentoHover,
    required this.acentoSuave,
    required this.acentoContraste,
    required this.marca,
    required this.lateralFundo,
    required this.lateralTexto,
    required this.lateralSuave,
    required this.lateralAtivo,
    required this.ok,
    required this.okSuave,
    required this.alerta,
    required this.alertaSuave,
    required this.erro,
    required this.erroSuave,
    required this.erroContraste,
    required this.suporte,
    required this.suporteTexto,
    required this.falaEquipe,
  });

  final Color fundo, superficie, superficie2, texto, suave, borda, bordaForte;
  final Color acento, acentoHover, acentoSuave, acentoContraste, marca;
  final Color lateralFundo, lateralTexto, lateralSuave, lateralAtivo;
  final Color ok, okSuave, alerta, alertaSuave, erro, erroSuave, erroContraste;
  final Color suporte, suporteTexto, falaEquipe;

  static const light = FarolTokens(
    fundo: Color(0xFFF6F4EF),
    superficie: Color(0xFFFFFFFF),
    superficie2: Color(0xFFEEEBE4),
    texto: Color(0xFF161D2B),
    suave: Color(0xFF545B68),
    borda: Color(0xFFDEDAD1),
    bordaForte: Color(0xFF827C72),
    acento: Color(0xFF22304A),
    acentoHover: Color(0xFF131B2C),
    acentoSuave: Color(0xFFE6EAF2),
    acentoContraste: Color(0xFFFFFFFF),
    marca: Color(0xFFBD4E1C),
    lateralFundo: Color(0xFF131B2C),
    lateralTexto: Color(0xFFE6E3DC),
    lateralSuave: Color(0xFFA3ACBD),
    lateralAtivo: Color(0xFF24324D),
    ok: Color(0xFF2C6A4A),
    okSuave: Color(0xFFE3EFE7),
    alerta: Color(0xFF8A5A00),
    alertaSuave: Color(0xFFF6ECD5),
    erro: Color(0xFFB4233F),
    erroSuave: Color(0xFFF9E5E9),
    erroContraste: Color(0xFFFFFFFF),
    suporte: Color(0xFFE0B356),
    suporteTexto: Color(0xFF3B2A00),
    falaEquipe: Color(0xFFE6EAF2),
  );

  static const dark = FarolTokens(
    fundo: Color(0xFF121A29),
    superficie: Color(0xFF19233A),
    superficie2: Color(0xFF212D46),
    texto: Color(0xFFEEEBE5),
    suave: Color(0xFFA7AFBF),
    borda: Color(0xFF2A3650),
    bordaForte: Color(0xFF6C7891),
    acento: Color(0xFFA8BBDF),
    acentoHover: Color(0xFFC1CFEA),
    acentoSuave: Color(0xFF22304D),
    acentoContraste: Color(0xFF121A29),
    marca: Color(0xFFE8772F),
    lateralFundo: Color(0xFF0D1420),
    lateralTexto: Color(0xFFE6E3DC),
    lateralSuave: Color(0xFFA3ACBD),
    lateralAtivo: Color(0xFF212D46),
    ok: Color(0xFF7CC79F),
    okSuave: Color(0xFF173126),
    alerta: Color(0xFFE0B356),
    alertaSuave: Color(0xFF2D2615),
    erro: Color(0xFFF2839A),
    erroSuave: Color(0xFF3A1A25),
    erroContraste: Color(0xFF121A29),
    suporte: Color(0xFFE0B356),
    suporteTexto: Color(0xFF3B2A00),
    falaEquipe: Color(0xFF22304D),
  );

  @override
  FarolTokens copyWith() => this;

  @override
  FarolTokens lerp(covariant FarolTokens? other, double t) => t < .5 ? this : (other ?? this);
}

/// Espaços (base 4 px) e raios do painel.
abstract final class Esp {
  static const e1 = 4.0, e2 = 8.0, e3 = 12.0, e4 = 16.0, e6 = 24.0, e8 = 32.0;
  static const rSm = 6.0, rMd = 8.0, rLg = 10.0;

  /// Alvo de toque mínimo (painel: `--alvo: 44px`).
  static const alvo = 44.0;
}

extension FarolContext on BuildContext {
  FarolTokens get farol => Theme.of(this).extension<FarolTokens>() ?? FarolTokens.light;
}

ThemeData farolTheme(Brightness brightness) {
  final t = brightness == Brightness.dark ? FarolTokens.dark : FarolTokens.light;
  final scheme = ColorScheme(
    brightness: brightness,
    primary: t.acento,
    onPrimary: t.acentoContraste,
    primaryContainer: t.acentoSuave,
    onPrimaryContainer: t.texto,
    secondary: t.marca,
    onSecondary: t.acentoContraste,
    error: t.erro,
    onError: t.erroContraste,
    errorContainer: t.erroSuave,
    onErrorContainer: t.erro,
    surface: t.superficie,
    onSurface: t.texto,
    onSurfaceVariant: t.suave,
    surfaceContainerHighest: t.superficie2,
    surfaceContainerHigh: t.superficie2,
    surfaceContainer: t.fundo,
    surfaceContainerLow: t.fundo,
    surfaceContainerLowest: t.superficie,
    outline: t.bordaForte,
    outlineVariant: t.borda,
  );
  final shape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(Esp.rMd));
  const minSize = Size(Esp.alvo, Esp.alvo);
  // Estilos dos componentes partem da tipografia do tema (mesma fonte da plataforma).
  final base = ThemeData(useMaterial3: true, brightness: brightness).textTheme;
  return ThemeData(
    useMaterial3: true,
    brightness: brightness,
    colorScheme: scheme,
    scaffoldBackgroundColor: t.fundo,
    extensions: [t],
    appBarTheme: AppBarTheme(
      backgroundColor: t.superficie,
      foregroundColor: t.texto,
      elevation: 0,
      scrolledUnderElevation: 1,
      surfaceTintColor: Colors.transparent,
    ),
    cardTheme: CardThemeData(
      color: t.superficie,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Esp.rLg),
        side: BorderSide(color: t.borda),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: t.acento,
        foregroundColor: t.acentoContraste,
        minimumSize: minSize,
        shape: shape,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: t.acento,
        minimumSize: minSize,
        shape: shape,
        side: BorderSide(color: t.bordaForte),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(foregroundColor: t.acento, minimumSize: minSize),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: t.superficie,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Esp.rMd),
        borderSide: BorderSide(color: t.bordaForte),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Esp.rMd),
        borderSide: BorderSide(color: t.bordaForte),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: t.superficie,
      indicatorColor: t.acentoSuave,
    ),
    navigationRailTheme: NavigationRailThemeData(
      backgroundColor: t.lateralFundo,
      selectedIconTheme: IconThemeData(color: t.lateralTexto),
      unselectedIconTheme: IconThemeData(color: t.lateralSuave),
      selectedLabelTextStyle: base.labelMedium!.copyWith(
        color: t.lateralTexto,
        fontWeight: FontWeight.w600,
      ),
      unselectedLabelTextStyle: base.labelMedium!.copyWith(color: t.lateralSuave),
      indicatorColor: t.lateralAtivo,
    ),
    dividerTheme: DividerThemeData(color: t.borda, space: 1),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: t.acento,
      contentTextStyle: base.bodyMedium!.copyWith(color: t.acentoContraste),
    ),
  );
}
