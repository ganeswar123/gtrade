package in.tradebot.security;

import java.security.Principal;
import java.util.Map;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class SessionController {
    @GetMapping("/api/session")
    Map<String, Object> session(Principal principal, CsrfToken csrf) {
        return Map.of("authenticated", principal != null, "username", principal == null ? "" : principal.getName(),
                "csrfToken", csrf.getToken());
    }
}
