import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../core/theme/ithute_theme.dart';
import '../../shared/widgets/panel.dart';
import 'admin_bloc.dart';

class AdminRegistrationForm extends StatefulWidget {
  const AdminRegistrationForm({super.key, required this.state});
  final AdminState state;

  @override
  State<AdminRegistrationForm> createState() => _AdminRegistrationFormState();
}

class _AdminRegistrationFormState extends State<AdminRegistrationForm> {
  final form = GlobalKey<FormState>();
  final email = TextEditingController();
  final password = TextEditingController();
  final confirmation = TextEditingController();

  @override
  void dispose() {
    email.dispose();
    password.dispose();
    confirmation.dispose();
    super.dispose();
  }

  void submit() {
    if (widget.state.busy || !form.currentState!.validate()) return;
    context.read<AdminBloc>().add(AdminSubmitted(email.text, password.text));
  }

  @override
  Widget build(BuildContext context) {
    final state = widget.state;
    final bloc = context.read<AdminBloc>();
    const intro = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      CircleAvatar(
        radius: 24,
        backgroundColor: Color(0xffdef4ee),
        child: Icon(Icons.person_add_alt_1_outlined, color: teal),
      ),
      SizedBox(height: 14),
      Text('Register admin', style: TextStyle(
          fontSize: 22, fontFamily: 'DM Sans', fontWeight: FontWeight.w700, color: ink)),
      SizedBox(height: 8),
      Text(
        'This person can manage research and admissions. Only account managers can add staff.',
        style: TextStyle(color: muted, height: 1.5),
      ),
      SizedBox(height: 16),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(Icons.key_outlined, size: 18, color: teal),
        SizedBox(width: 8),
        Expanded(child: Text('They must change their password at first sign-in.',
            style: TextStyle(color: ink, height: 1.4, fontWeight: FontWeight.w500))),
      ]),
    ]);
    final fields = Form(
        key: form,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          TextFormField(
            controller: email,
            enabled: !state.busy,
            keyboardType: TextInputType.emailAddress,
            textInputAction: TextInputAction.next,
            autocorrect: false,
            autofillHints: null,
            decoration: const InputDecoration(
              labelText: 'Email address',
              prefixIcon: Icon(Icons.alternate_email),
              hintText: 'name@ithute.co.ls',
            ),
            validator: (value) {
              final address = (value ?? '').trim();
              return address.length <= 254 && RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(address)
                  ? null
                  : 'Enter a valid email address.';
            },
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: password,
            enabled: !state.busy,
            obscureText: !state.revealed,
            autocorrect: false,
            enableSuggestions: false,
            autofillHints: null,
            textInputAction: TextInputAction.next,
            decoration: InputDecoration(
              labelText: 'Temporary password',
              helperText: 'Use at least 12 characters. Share it privately with the new admin.',
              helperMaxLines: 3,
              prefixIcon: const Icon(Icons.lock_outline),
              suffixIcon: IconButton(
                tooltip: state.revealed ? 'Hide password' : 'Show password',
                icon: Icon(state.revealed ? Icons.visibility_off_outlined : Icons.visibility_outlined),
                onPressed: state.busy ? null : () => bloc.add(const PasswordVisibilityToggled()),
              ),
            ),
            validator: (value) {
              final secret = value ?? '';
              if (secret.trim().runes.length < 12) return 'Use at least 12 characters.';
              if (utf8.encode(secret).length > 72) return 'Use at most 72 bytes.';
              return null;
            },
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: confirmation,
            enabled: !state.busy,
            obscureText: true,
            autocorrect: false,
            enableSuggestions: false,
            autofillHints: null,
            onFieldSubmitted: (_) => submit(),
            decoration: const InputDecoration(
              labelText: 'Confirm temporary password',
              prefixIcon: Icon(Icons.lock_outline),
            ),
            validator: (value) => value == password.text ? null : 'Passwords do not match.',
          ),
          if (state.error != null)
            Padding(
              padding: const EdgeInsets.only(top: 16),
              child: Semantics(
                liveRegion: true,
                child: Text(state.error!,
                    style: TextStyle(color: Theme.of(context).colorScheme.error)),
              ),
            ),
          const SizedBox(height: 18),
          Wrap(alignment: WrapAlignment.end, spacing: 12, runSpacing: 10, children: [
            OutlinedButton(
              onPressed: state.busy ? null : () => bloc.add(const AdminFormToggled()),
              child: const Text('Cancel'),
            ),
            FilledButton.icon(
              onPressed: state.busy ? null : submit,
              icon: const Icon(Icons.person_add_alt_1_outlined),
              label: Text(state.busy ? 'Please wait…' : 'Create administrator'),
            ),
          ]),
        ]),
    );
    return IthutePanel(
      padding: const EdgeInsets.all(26),
      child: LayoutBuilder(builder: (context, size) {
        if (size.maxWidth < 770) {
          return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            intro, const SizedBox(height: 24), fields,
          ]);
        }
        return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Expanded(flex: 2, child: intro),
          const SizedBox(width: 48),
          Expanded(flex: 3, child: fields),
        ]);
      }),
    );
  }
}
