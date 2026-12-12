import 'package:flutter/material.dart';
import '../../core/theme/ithute_theme.dart';
import '../../shared/widgets/panel.dart';

String tuitionLabel(Map intake) {
  final tuition = intake['tuition_maloti'];
  return tuition == null ? 'Tuition not set' : 'Tuition: M$tuition';
}

class RegistrationHeader extends StatelessWidget {
  const RegistrationHeader({super.key, required this.step});
  final int step;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(24),
    decoration: BoxDecoration(
      gradient: const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [ink, Color(0xff12665e), teal],
      ),
      borderRadius: BorderRadius.circular(24),
      boxShadow: const [
        BoxShadow(
          color: Color(0x26102c35),
          blurRadius: 24,
          offset: Offset(0, 8),
        ),
      ],
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.school_rounded, color: Color(0xffb9f4e1), size: 32),
        const SizedBox(height: 12),
        const Text(
          'ITHUTE SCHOOL · ADMISSIONS',
          style: TextStyle(
            color: Color(0xffb9f4e1),
            fontSize: 11,
            letterSpacing: 1.4,
            fontWeight: FontWeight.w800,
          ),
        ),
        const SizedBox(height: 8),
        const Text(
          'Student registration',
          style: TextStyle(
            color: Colors.white,
            fontSize: 30,
            letterSpacing: -.8,
            fontWeight: FontWeight.w800,
            height: 1.15,
          ),
        ),
        const SizedBox(height: 8),
        const Text(
          'Take the next step in your technology journey.',
          style: TextStyle(color: Color(0xffe1f2ef), fontSize: 15),
        ),
        const SizedBox(height: 20),
        Row(
          children: [
            for (var i = 0; i < 3; i++)
              Expanded(
                child: Padding(
                  padding: EdgeInsets.only(right: i == 2 ? 0 : 6),
                  child: Container(
                    height: 4,
                    decoration: BoxDecoration(
                      color: i <= step
                          ? const Color(0xffb9f4e1)
                          : Colors.white24,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Text(
          'Step ${step + 1} of 3 · ${['Choose intake', 'Your details', 'Confirmation'][step]}',
          style: const TextStyle(
            color: Colors.white,
            fontWeight: FontWeight.w600,
            fontSize: 13,
          ),
        ),
      ],
    ),
  );
}

class IntakeOption extends StatelessWidget {
  const IntakeOption({
    super.key,
    required this.intake,
    required this.onSelected,
  });
  final Map intake;
  final VoidCallback? onSelected;

  @override
  Widget build(BuildContext context) => Card(
    clipBehavior: Clip.antiAlias,
    margin: const EdgeInsets.only(bottom: 12),
    child: ListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      leading: Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(
          color: const Color(0xffe0f2ef),
          borderRadius: BorderRadius.circular(12),
        ),
        child: const Icon(Icons.calendar_month_outlined, color: teal),
      ),
      title: Text(
        intake['label'].toString(),
        style: const TextStyle(color: ink, fontWeight: FontWeight.w700),
      ),
      subtitle: Text(
        '${intake['course']}\n${tuitionLabel(intake)}',
        style: const TextStyle(color: muted, height: 1.5),
      ),
      trailing: const Icon(Icons.chevron_right_rounded, color: teal),
      onTap: onSelected,
    ),
  );
}

class RegistrationMessage extends StatelessWidget {
  const RegistrationMessage({
    super.key,
    required this.icon,
    required this.title,
    required this.message,
    this.reference,
  });
  final IconData icon;
  final String title;
  final String message;
  final String? reference;

  @override
  Widget build(BuildContext context) => IthutePanel(
    padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 32),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Container(
          width: 60,
          height: 60,
          decoration: BoxDecoration(
            color: const Color(0xffe0f2ef),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Icon(icon, size: 30, color: teal),
        ),
        const SizedBox(height: 16),
        Text(
          title,
          textAlign: TextAlign.center,
          style: const TextStyle(
            fontSize: 22,
            height: 1.2,
            fontWeight: FontWeight.w800,
            color: ink,
          ),
        ),
        const SizedBox(height: 8),
        Text(
          message,
          textAlign: TextAlign.center,
          style: const TextStyle(color: muted, height: 1.5),
        ),
        if (reference != null) ...[
          const SizedBox(height: 20),
          const Text(
            'Keep your application reference:',
            textAlign: TextAlign.center,
            style: TextStyle(color: muted),
          ),
          const SizedBox(height: 8),
          Container(
            width: double.infinity,
            decoration: BoxDecoration(
              color: canvas,
              borderRadius: BorderRadius.circular(12),
            ),
            padding: const EdgeInsets.all(16),
            child: SelectableText(
              reference!,
              textAlign: TextAlign.center,
              style: const TextStyle(
                color: teal,
                fontWeight: FontWeight.w800,
                fontSize: 18,
              ),
            ),
          ),
        ],
      ],
    ),
  );
}

class RegistrationDetailsForm extends StatelessWidget {
  const RegistrationDetailsForm({
    super.key,
    required this.formKey,
    required this.intake,
    required this.first,
    required this.last,
    required this.phone,
    required this.adult,
    required this.consent,
    required this.sending,
    required this.onAdult,
    required this.onConsent,
    required this.onSubmit,
    required this.onBack,
  });
  final GlobalKey<FormState> formKey;
  final Map intake;
  final TextEditingController first, last, phone;
  final bool adult, consent, sending;
  final ValueChanged<bool> onAdult, onConsent;
  final VoidCallback onSubmit, onBack;

  @override
  Widget build(BuildContext context) {
    Widget nameField(TextEditingController controller, String label) =>
        TextFormField(
          controller: controller,
          enabled: !sending,
          maxLength: 120,
          textCapitalization: TextCapitalization.words,
          textInputAction: TextInputAction.next,
          decoration: InputDecoration(
            labelText: label,
            prefixIcon: const Icon(Icons.person_outline),
            counterText: '',
          ),
          validator: (value) => (value ?? '').trim().isEmpty
              ? 'Enter ${label.toLowerCase()}'
              : null,
        );
    return IthutePanel(
      child: Form(
        key: formKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              intake['label'].toString(),
              style: const TextStyle(
                color: ink,
                fontSize: 22,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              tuitionLabel(intake),
              style: const TextStyle(color: teal, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 16),
            const Divider(),
            const SizedBox(height: 12),
            const Text(
              'Personal information',
              style: TextStyle(
                color: ink,
                fontSize: 17,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 16),
            LayoutBuilder(
              builder: (context, c) {
                final fields = [
                  nameField(first, 'First name'),
                  nameField(last, 'Last name'),
                ];
                if (c.maxWidth >= 500) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(child: fields.first),
                      const SizedBox(width: 12),
                      Expanded(child: fields.last),
                    ],
                  );
                }
                return Column(
                  children: [
                    fields.first,
                    const SizedBox(height: 12),
                    fields.last,
                  ],
                );
              },
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: phone,
              enabled: !sending,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(
                labelText: 'Phone number',
                hintText: '+266...',
                prefixIcon: Icon(Icons.phone_outlined),
              ),
              validator: (v) =>
                  RegExp(r'^\+?[0-9]{8,15}$').hasMatch((v ?? '').trim())
                  ? null
                  : 'Enter a valid phone number',
            ),
            const SizedBox(height: 20),
            const Divider(),
            const SizedBox(height: 8),
            const Text(
              'Consent and submission',
              style: TextStyle(
                color: ink,
                fontSize: 17,
                fontWeight: FontWeight.w700,
              ),
            ),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: adult,
              onChanged: sending ? null : (v) => onAdult(v == true),
              title: const Text('I am 18 years or older.'),
            ),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: consent,
              onChanged: sending ? null : (v) => onConsent(v == true),
              title: const Text(
                'I agree to Ithute School using my submitted details to process and contact me about this application.',
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'Submitting does not guarantee admission or require payment now.',
              style: TextStyle(color: muted, fontSize: 13),
            ),
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: sending || !adult || !consent ? null : onSubmit,
              icon: sending
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.arrow_forward_rounded),
              label: Text(sending ? 'Submitting…' : 'Submit application'),
            ),
            const SizedBox(height: 8),
            TextButton(
              onPressed: sending ? null : onBack,
              child: const Text('Back to intakes'),
            ),
          ],
        ),
      ),
    );
  }
}
