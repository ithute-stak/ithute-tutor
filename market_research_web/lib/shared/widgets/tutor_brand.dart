import 'package:flutter/material.dart';

/// Compact lockup for the gradient app bar. The transparent mark is exported
/// from web/brand/ithute-tutor.svg at 192 px for high-density screens.
class TutorBrand extends StatelessWidget {
  const TutorBrand({super.key});

  @override
  Widget build(BuildContext context) => FittedBox(
    fit: BoxFit.scaleDown,
    alignment: AlignmentDirectional.centerStart,
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Image.asset(
          'assets/ithute-tutor.png',
          width: 34,
          height: 34,
          excludeFromSemantics: true,
        ),
        const SizedBox(width: 9),
        const Text.rich(
          TextSpan(
            text: 'Ithute ',
            children: [
              TextSpan(
                text: 'Tutor',
                style: TextStyle(color: Color(0xff71edcf)),
              ),
            ],
          ),
          style: TextStyle(
            color: Colors.white,
            fontSize: 20,
            fontFamily: 'DM Sans',
            letterSpacing: -.6,
            fontWeight: FontWeight.w700,
          ),
        ),
      ],
    ),
  );
}
