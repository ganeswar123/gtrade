package in.tradebot.security;

import jakarta.validation.constraints.NotBlank;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.provisioning.InMemoryUserDetailsManager;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CookieCsrfTokenRepository;
import org.springframework.security.web.csrf.CsrfTokenRequestAttributeHandler;
import org.springframework.validation.annotation.Validated;

@Configuration
public class SecurityConfiguration {
    @Validated
    @ConfigurationProperties("tradebot.security")
    public record Settings(@NotBlank String username, @NotBlank String passwordHash) {}

    @Bean
    UserDetailsService users(Settings settings) {
        if (!settings.passwordHash().startsWith("{bcrypt}")) {
            throw new IllegalArgumentException("APP_PASSWORD_HASH must be a {bcrypt} encoded password");
        }
        return new InMemoryUserDetailsManager(User.withUsername(settings.username())
                .password(settings.passwordHash()).roles("OWNER").build());
    }

    @Bean
    SecurityFilterChain security(HttpSecurity http, org.springframework.boot.autoconfigure.web.ServerProperties server) throws Exception {
        var csrfRepository = CookieCsrfTokenRepository.withHttpOnlyFalse();
        csrfRepository.setCookieCustomizer(cookie -> cookie.sameSite("Lax")
                .secure(Boolean.TRUE.equals(server.getServlet().getSession().getCookie().getSecure())));
        return http.authorizeHttpRequests(auth -> auth
                        .requestMatchers("/actuator/health", "/api/session").permitAll()
                        .anyRequest().hasRole("OWNER"))
                .csrf(csrf -> csrf.csrfTokenRepository(csrfRepository)
                        .csrfTokenRequestHandler(new CsrfTokenRequestAttributeHandler()))
                .formLogin(form -> form.loginProcessingUrl("/api/login")
                        .successHandler((request, response, authentication) -> response.setStatus(204))
                        .failureHandler((request, response, exception) -> response.sendError(401)))
                .logout(logout -> logout.logoutUrl("/api/logout")
                        .logoutSuccessHandler((request, response, authentication) -> response.setStatus(204)))
                .exceptionHandling(errors -> errors.authenticationEntryPoint(
                        (request, response, exception) -> response.sendError(401)))
                .build();
    }
}
