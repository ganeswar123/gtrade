package in.tradebot;

import com.fasterxml.jackson.databind.ObjectMapper;
import in.tradebot.account.AccountRepository;
import in.tradebot.historical.Candle;
import in.tradebot.historical.DatasetRepository;
import in.tradebot.historical.HistoricalRequest;
import in.tradebot.security.CredentialCipher;
import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.web.servlet.MockMvc;
import static org.assertj.core.api.Assertions.*;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest
@AutoConfigureMockMvc
class ApplicationIntegrationTest {
    @Autowired MockMvc mvc;
    @Autowired AccountRepository accounts;
    @Autowired DatasetRepository datasets;
    @Autowired CredentialCipher cipher;
    @Autowired JdbcClient jdbc;
    @Autowired ObjectMapper mapper;

    @Test void unauthenticatedApiIsProtectedAndSessionExposesCsrf() throws Exception {
        mvc.perform(get("/api/accounts")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/session")).andExpect(status().isOk()).andExpect(jsonPath("$.authenticated").value(false))
                .andExpect(jsonPath("$.csrfToken").isNotEmpty());
    }
    @Test @WithMockUser(roles="OWNER") void requiresCsrfAndNeverEnablesLiveOrders() throws Exception {
        mvc.perform(post("/api/execution/orders")).andExpect(status().isForbidden());
        mvc.perform(post("/api/execution/orders").with(csrf())).andExpect(status().isConflict());
        mvc.perform(get("/api/execution/readiness")).andExpect(jsonPath("$.enabled").value(false));
    }
    @Test @WithMockUser(roles="OWNER") void createsAccountWithoutExposingStoredCredentials() throws Exception {
        var account = accounts.create("Integration account",AccountRepository.Broker.ZERODHA,"TEST123");
        accounts.saveKeys(account.id(),"testkey","test-secret-value");
        String encrypted = jdbc.sql("select api_secret from broker_account where id=?").param(account.id()).query(String.class).single();
        assertThat(encrypted).doesNotContain("test-secret-value");
        assertThat(cipher.decrypt(encrypted)).isEqualTo("test-secret-value");
        mvc.perform(get("/api/accounts")).andExpect(status().isOk()).andExpect(content().string(org.hamcrest.Matchers.not(org.hamcrest.Matchers.containsString("test-secret-value"))));
    }
    @Test void cipherRejectsTamperingAndUsesRandomNonces() {
        String first = cipher.encrypt("secret");
        assertThat(first).isNotEqualTo(cipher.encrypt("secret"));
        assertThatThrownBy(() -> cipher.decrypt(first.substring(0,first.length()-5)+"AAAAA")).isInstanceOf(IllegalStateException.class);
    }
    @Test @WithMockUser(roles="OWNER") void brokerDatasetPersistsAndResearchSubmissionRunsWithoutNetwork() throws Exception {
        var account = accounts.create("Dataset account",AccountRepository.Broker.DHAN,"TEST456");
        var request = new HistoricalRequest(account.id(),"Fixture dataset","1333","NSE_EQ","EQUITY",1,
                LocalDate.of(2025,1,6),LocalDate.of(2025,1,6),1,true,true);
        var bars = java.util.stream.IntStream.range(0,30).mapToObj(i -> {
            var value = BigDecimal.valueOf(100 + i % 5);
            return new Candle(Instant.parse("2025-01-06T03:45:00Z").plusSeconds(i*60L),value,value,value,value,100);
        }).toList();
        var dataset = datasets.save(request,bars);
        assertThat(datasets.bars(dataset.id())).isEqualTo(bars);
        String config = "{\"datasetId\":\"" + dataset.id() + "\",\"config\":{\"strategy\":{\"kind\":\"EMA_CROSSOVER\",\"fastPeriod\":1,\"slowPeriod\":2,\"openingRangeMinutes\":15},\"initialCapital\":1000,\"quantity\":1,\"lotSize\":1,\"stopFraction\":0,\"targetFraction\":0,\"slippageBps\":0,\"chargeBps\":0,\"fixedChargePerOrder\":0}}";
        var response = mvc.perform(post("/api/research/backtests").with(csrf()).contentType("application/json").content(config))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        String id = mapper.readTree(response).path("id").asText();
        org.awaitility.Awaitility.await().pollInSameThread().atMost(java.time.Duration.ofSeconds(10)).untilAsserted(() -> {
            mvc.perform(get("/api/research/"+id)).andExpect(status().isOk()).andExpect(jsonPath("$.status").value("COMPLETED"))
                    .andExpect(jsonPath("$.resultJson").isNotEmpty());
        });
        var summaries = mvc.perform(get("/api/research")).andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        for (var summary : mapper.readTree(summaries)) assertThat(summary.path("resultJson").isNull()).isTrue();
    }
}
